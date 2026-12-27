"""Argon2id parola karma, oturum belirteçleri, Fernet şifreleme, TOTP ve rate-limit."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict, deque
from typing import Optional

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


_ph = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
)

# Bellek içi hız sınırlayıcı (giriş ve eşleştirme için)
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def needs_rehash(password_hash: str) -> bool:
    return _ph.check_needs_rehash(password_hash)


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def generate_user_code(length: int = 8) -> str:
    # Karıştırılabilir karakterler (0,O,1,I,L) hariç okunabilir 8 karakterli kod
    alphabet = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def hash_token(raw_token: str, *, pepper: Optional[str] = None) -> str:
    settings = get_settings()
    key = (pepper or settings.session_secret).encode("utf-8")
    return hmac.new(key, raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_device_token(raw_token: str) -> str:
    settings = get_settings()
    return hash_token(raw_token, pepper=settings.device_token_pepper)


def _get_fernet() -> Fernet:
    settings = get_settings()
    raw = settings.token_encryption_key.encode("utf-8")
    try:
        return Fernet(raw)
    except ValueError:
        # Render generateValue vb. rastgele yüksek entropili sırlardan deterministik 32-byte Fernet anahtarı türet
        derived = base64.urlsafe_b64encode(hashlib.sha256(raw).digest())
        return Fernet(derived)


def encrypt_secret(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str) -> Optional[str]:
    try:
        return _get_fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken:
        return None


def create_totp_secret() -> str:
    return pyotp.random_base32()


def totp_provisioning_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="MindMeet AI")


def verify_totp_code(secret: str, code: str) -> bool:
    clean = re.sub(r"\s+", "", code or "")
    if not clean.isdigit() or len(clean) != 6:
        return False
    return pyotp.TOTP(secret).verify(clean, valid_window=1)


def check_rate_limit(key: str, *, max_hits: int, window_seconds: int) -> bool:
    """True -> izinli, False -> hız sınırı aşıldı."""
    now = time.monotonic()
    q = _rate_buckets[key]
    cutoff = now - window_seconds
    while q and q[0] < cutoff:
        q.popleft()
    if len(q) >= max_hits:
        return False
    q.append(now)
    return True


def reset_rate_limits() -> None:
    _rate_buckets.clear()


def redact_email(email: str) -> str:
    """Loglarda e-postayı gizler."""
    if not email or "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    prefix = local[:1] if local else ""
    return f"{prefix}***@{domain}"


TR_ASCII_MAP = str.maketrans({
    "ç": "c", "Ç": "C",
    "ğ": "g", "Ğ": "G",
    "ı": "i", "İ": "I",
    "ö": "o", "Ö": "O",
    "ş": "s", "Ş": "S",
    "ü": "u", "Ü": "U",
})


def to_lcd_ascii(text: str, max_len: int = 16) -> str:
    """Türkçe karakterleri 16x2 LCD için ASCII'ye çevirir ve temizler."""
    cleaned = (text or "").translate(TR_ASCII_MAP)
    cleaned = "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in cleaned)
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return "Toplanti"[:max_len]
    return cleaned[:max_len]


def safe_csv_cell(value: object) -> str:
    """CSV formül enjeksiyonunu (=, +, -, @, tab, cr) engeller."""
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s

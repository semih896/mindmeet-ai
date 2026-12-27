#!/usr/bin/env python3
"""MindMeet AI yerel geliştirme ve üretim için güvenli sır üretici.

.env dosyasını oluşturur veya eksik yer tutucuları rastgele kriptografik sırlarla doldurur.
Asla gizli değerleri stdout'a basmaz.
"""
from __future__ import annotations

import base64
import pathlib
import secrets
import sys


ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV_EXAMPLE = ROOT / ".env.example"
ENV_FILE = ROOT / ".env"


def gen_fernet_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")


def main() -> int:
    force = "--force" in sys.argv
    if ENV_FILE.exists() and not force:
        print(".env zaten mevcut. Üzerine yazmak için --force kullanın.")
        return 0

    if not ENV_EXAMPLE.exists():
        print(".env.example bulunamadı.", file=sys.stderr)
        return 1

    app_pass = secrets.token_urlsafe(24)
    admin_pass = secrets.token_urlsafe(24)
    replacements = {
        "CHANGE_ME_GENERATE_WITH_GEN_SECRETS_PY": secrets.token_urlsafe(48),
        "CHANGE_ME_32_BYTE_FERNET_KEY": gen_fernet_key(),
        "CHANGE_ME_APP_PASS": app_pass,
        "CHANGE_ME_ADMIN_PASS": admin_pass,
        "CHANGE_ME_DEVICE_PEPPER": secrets.token_urlsafe(32),
    }

    content = ENV_EXAMPLE.read_text(encoding="utf-8")
    for placeholder, value in replacements.items():
        content = content.replace(placeholder, value)

    ENV_FILE.write_text(content, encoding="utf-8")
    print(f".env oluşturuldu: {ENV_FILE} (gizli değerler ekrana yazdırılmadı).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

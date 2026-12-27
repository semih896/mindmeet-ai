"""Ses/metin dosya içe aktarma, FFmpeg doğrulama, AudioWorklet PCM birleştirme ve faster-whisper STT."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from app.config import get_settings


ALLOWED_AUDIO_EXTS = {".wav", ".m4a", ".mp3", ".webm", ".ogg"}
ALLOWED_TEXT_EXTS = {".txt", ".srt", ".vtt"}

# Magic byte başlık kontrolleri (gerçek dosya türü doğrulaması)
MAGIC_SIGNATURES = {
    ".wav": [b"RIFF"],
    ".mp3": [b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"],
    ".m4a": [b"ftyp"],  # offset 4
    ".webm": [b"\x1a\x45\xdf\xa3"],
    ".ogg": [b"OggS"],
}


@dataclass
class ParsedSegment:
    seq: int
    start_ms: int
    end_ms: int
    speaker_label: str
    text: str


def sanitize_filename(filename: str) -> str:
    base = Path(filename or "yukleme").name
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "_", base).strip("._")
    return clean[:160] or "yukleme"


def validate_magic_bytes(ext: str, content: bytes) -> bool:
    ext = ext.lower()
    if ext in ALLOWED_TEXT_EXTS:
        try:
            content.decode("utf-8-sig")
            return True
        except UnicodeDecodeError:
            try:
                content.decode("cp1254")
                return True
            except UnicodeDecodeError:
                return False
    if ext == ".m4a":
        return len(content) >= 12 and content[4:8] == b"ftyp"
    sigs = MAGIC_SIGNATURES.get(ext, [])
    return any(content.startswith(sig) for sig in sigs)


def _ts_to_ms(ts: str) -> int:
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    if len(parts) == 3:
        h, m, s = parts
    elif len(parts) == 2:
        h, m, s = "0", parts[0], parts[1]
    else:
        return 0
    sec_parts = s.split(".")
    sec = int(sec_parts[0])
    ms = int(sec_parts[1].ljust(3, "0")[:3]) if len(sec_parts) > 1 else 0
    return (int(h) * 3600 + int(m) * 60 + sec) * 1000 + ms


def parse_srt_vtt_txt(ext: str, content: bytes) -> list[ParsedSegment]:
    """SRT, VTT ve düz TXT metinlerini zaman damgalı segmentlere dönüştürür."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1254", errors="replace")

    ext = ext.lower()
    segments: list[ParsedSegment] = []

    if ext in (".srt", ".vtt"):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if ext == ".vtt":
            text = re.sub(r"^WEBVTT.*?\n\n", "", text, flags=re.S)
        blocks = [b.strip() for b in re.split(r"\n{2,}", text) if b.strip()]
        time_re = re.compile(
            r"(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3}|\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*"
            r"(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3}|\d{1,2}:\d{2}[.,]\d{1,3})"
        )
        seq = 1
        for block in blocks:
            lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
            time_idx = -1
            m = None
            for i, ln in enumerate(lines):
                m = time_re.search(ln)
                if m:
                    time_idx = i
                    break
            if time_idx == -1 or m is None:
                continue
            start_ms = _ts_to_ms(m.group(1))
            end_ms = _ts_to_ms(m.group(2))
            body = " ".join(lines[time_idx + 1 :]).strip()
            body = re.sub(r"<[^>]+>", "", body).strip()
            if not body:
                continue
            speaker = "Konuşmacı 1"
            spk_match = re.match(r"^([A-Za-zÇĞİÖŞÜçğıöşü0-9 _.-]{2,32}):\s+(.+)$", body)
            if spk_match:
                speaker = spk_match.group(1).strip()
                body = spk_match.group(2).strip()
            segments.append(
                ParsedSegment(
                    seq=seq,
                    start_ms=start_ms,
                    end_ms=max(end_ms, start_ms + 1000),
                    speaker_label=speaker,
                    text=body,
                )
            )
            seq += 1
        return segments

    # Düz metin (.txt): satır satır, varsa [MM:SS] ve Konuşmacı: önekini oku
    lines = [ln.strip() for ln in text.replace("\r\n", "\n").split("\n") if ln.strip()]
    for idx, ln in enumerate(lines, start=1):
        start_ms = (idx - 1) * 15000
        ts_m = re.match(r"^\[?(\d{1,2}:\d{2}(?::\d{2})?)\]?\s+(.+)$", ln)
        if ts_m:
            raw_t = ts_m.group(1)
            if raw_t.count(":") == 1:
                raw_t = f"00:{raw_t}"
            start_ms = _ts_to_ms(f"{raw_t}.000")
            ln = ts_m.group(2).strip()
        speaker = "Konuşmacı 1"
        spk_m = re.match(r"^([A-Za-zÇĞİÖŞÜçğıöşü0-9 _.-]{2,32}):\s+(.+)$", ln)
        if spk_m:
            speaker = spk_m.group(1).strip()
            ln = spk_m.group(2).strip()
        segments.append(
            ParsedSegment(
                seq=idx,
                start_ms=start_ms,
                end_ms=start_ms + 10000,
                speaker_label=speaker,
                text=ln,
            )
        )
    return segments


def probe_audio_duration_ms(file_path: Path) -> Optional[int]:
    """FFprobe veya Python wave ile ses süresini güvenli biçimde ölçer."""
    if file_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(file_path), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate() or 16000
                return int((frames / rate) * 1000)
        except Exception:
            pass
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            proc = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(file_path),
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return int(float(proc.stdout.strip()) * 1000)
        except Exception:
            pass
    return None


def convert_to_16k_mono_wav(src_path: Path, dst_path: Path) -> bool:
    """FFmpeg ile izole 16 kHz mono WAV dönüştürme."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        if src_path.suffix.lower() == ".wav":
            shutil.copy2(src_path, dst_path)
            return True
        return False
    proc = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(src_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "wav",
            str(dst_path),
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    return proc.returncode == 0 and dst_path.exists()


_whisper_model = None
_whisper_status_cache: Optional[dict[str, Any]] = None


def get_stt_status() -> dict[str, Any]:
    """faster-whisper + ffmpeg hazır olma ve model boyutu bilgisini döndürür."""
    global _whisper_status_cache
    settings = get_settings()
    model_sizes_mb = {"tiny": 75, "base": 145, "small": 465, "medium": 1450, "large-v3": 2950}
    ffmpeg_ok = bool(shutil.which("ffmpeg"))

    faster_whisper_installed = False
    try:
        import faster_whisper  # noqa: F401

        faster_whisper_installed = True
    except ImportError:
        faster_whisper_installed = False

    cache_dir = Path(settings.stt_cache_dir)
    if not cache_dir.is_absolute():
        cache_dir = (Path(__file__).resolve().parents[3] / cache_dir).resolve()
    model_cached = cache_dir.exists() and any(cache_dir.glob("*"))

    _whisper_status_cache = {
        "enabled": settings.stt_enabled,
        "provider": "faster-whisper" if faster_whisper_installed else "manual_only",
        "model": settings.stt_model,
        "device": settings.stt_device,
        "compute_type": settings.stt_compute_type,
        "estimated_download_mb": model_sizes_mb.get(settings.stt_model, 465),
        "faster_whisper_installed": faster_whisper_installed,
        "model_cached": model_cached,
        "ffmpeg_available": ffmpeg_ok,
        "mode_label": (
            f"Yerel STT hazır (faster-whisper {settings.stt_model} / {settings.stt_compute_type})"
            if faster_whisper_installed
            else "Metin arama ve elle inceleme (faster-whisper ağırlıkları yüklü değil)"
        ),
    }
    return _whisper_status_cache


def transcribe_audio_file(audio_path: Path, *, language: str = "tr") -> tuple[list[ParsedSegment], dict[str, Any]]:
    """Ses dosyasını faster-whisper ile yerelde çözümler; model yoksa şeffaf biçimde bildirir.

    MIMARI.md: 'Model yoksa açıkça Metin arama ve elle inceleme modu kullan.
    Demo verisini kullanıcının analiz sonucu olarak sunma.'
    """
    global _whisper_model
    settings = get_settings()
    status_info = get_stt_status()

    if not settings.stt_enabled or not status_info["faster_whisper_installed"]:
        return [], {
            "transcribed": False,
            "mode": "manual_review",
            "message": "Yerel konuşma çözümleme modeli (faster-whisper) kurulu değil; kayıt saklandı/işlendi ve metin arama / elle not inceleme modunda devam edilebilir.",
        }

    with tempfile.TemporaryDirectory(prefix="mm_stt_") as tmpdir:
        wav_path = Path(tmpdir) / "normalized_16k.wav"
        if not convert_to_16k_mono_wav(audio_path, wav_path):
            return [], {
                "transcribed": False,
                "mode": "conversion_error",
                "message": "Ses dosyası 16 kHz mono WAV biçimine dönüştürülemedi.",
            }

        try:
            from faster_whisper import WhisperModel

            if _whisper_model is None:
                cache_dir = Path(settings.stt_cache_dir)
                if not cache_dir.is_absolute():
                    cache_dir = (Path(__file__).resolve().parents[3] / cache_dir).resolve()
                cache_dir.mkdir(parents=True, exist_ok=True)
                _whisper_model = WhisperModel(
                    settings.stt_model,
                    device=settings.stt_device,
                    compute_type=settings.stt_compute_type,
                    download_root=str(cache_dir),
                )
            segs_iter, info = _whisper_model.transcribe(str(wav_path), language=language, vad_filter=True)
            parsed: list[ParsedSegment] = []
            for idx, seg in enumerate(segs_iter, start=1):
                txt = (seg.text or "").strip()
                if not txt:
                    continue
                parsed.append(
                    ParsedSegment(
                        seq=idx,
                        start_ms=int(seg.start * 1000),
                        end_ms=int(seg.end * 1000),
                        speaker_label="Konuşmacı 1",  # Ayrı konuşmacı modeli yoksa kimlik uydurma!
                        text=txt,
                    )
                )
            return parsed, {
                "transcribed": True,
                "mode": "faster_whisper",
                "language": getattr(info, "language", language),
                "duration_ms": int(getattr(info, "duration", 0) * 1000),
            }
        except Exception as exc:
            return [], {
                "transcribed": False,
                "mode": "stt_runtime_error",
                "message": f"Yerel STT çalıştırılamadı ({type(exc).__name__}); elle inceleme modu aktif.",
            }


def save_storage_bytes(workspace_id: uuid.UUID, subdir: str, filename: str, data: bytes) -> tuple[str, str]:
    """Özel dosyaları web kökü dışındaki kalıcı volume içine kaydeder."""
    settings = get_settings()
    safe_name = sanitize_filename(filename)
    key = f"{workspace_id}/{subdir}/{uuid.uuid4().hex}_{safe_name}"
    target = settings.resolved_storage_dir / key
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    return key, sha


def read_storage_bytes(storage_key: str) -> Optional[bytes]:
    settings = get_settings()
    base = settings.resolved_storage_dir
    target = (base / storage_key).resolve()
    if not str(target).startswith(str(base)):
        return None
    if not target.exists():
        return None
    return target.read_bytes()


def delete_storage_key(storage_key: Optional[str]) -> bool:
    if not storage_key:
        return False
    settings = get_settings()
    base = settings.resolved_storage_dir
    target = (base / storage_key).resolve()
    if not str(target).startswith(str(base)):
        return False
    if target.exists():
        target.unlink(missing_ok=True)
        return True
    return False

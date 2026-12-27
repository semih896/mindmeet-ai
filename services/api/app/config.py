"""MindMeet AI yapılandırma ve başlangıç doğrulaması."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_url: str = "http://localhost:5173"
    api_url: str = "http://localhost:8000"
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    session_secret: str = Field(..., min_length=16)
    token_encryption_key: str = Field(..., min_length=32)
    session_cookie_secure: bool = False
    enable_demo_seed: bool = False
    serve_static_dir: str = ""
    allow_hf_iframe: bool = False

    database_url: str
    database_url_unpooled: str = ""
    database_admin_url: str = ""

    storage_mode: Literal["local", "s3"] = "local"
    storage_local_dir: str = "./.local/storage"
    s3_endpoint: str = ""
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "eu-central-1"
    max_upload_mb: int = 50
    max_audio_seconds: int = 7200

    stt_enabled: bool = True
    stt_model: str = "small"
    stt_device: str = "cpu"
    stt_compute_type: str = "int8"
    stt_cache_dir: str = "./.local/whisper_cache"

    ai_provider: Literal["none", "gemini", "ollama", "local_extractor"] = "local_extractor"
    allow_external_ai: bool = False
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    embedding_model: str = "local-tr-hash-384"
    embedding_dim: int = 384

    smtp_host: str = ""
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "MindMeet AI <bildirim@mindmeet.local>"
    smtp_tls: bool = False

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_redirect_uri: str = ""

    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:destek@mindmeet.local"

    device_pair_ttl_seconds: int = 300
    device_pair_max_attempts: int = 10
    device_schedule_window_hours: int = 24
    device_schedule_max_events: int = 32
    device_long_poll_max_seconds: int = 25
    device_token_pepper: str = Field(..., min_length=16)

    worker_poll_interval_seconds: int = 2
    worker_lease_seconds: int = 60
    worker_heartbeat_seconds: int = 15
    worker_max_attempts: int = 5

    @model_validator(mode="after")
    def validate_production_guards(self) -> "Settings":
        if self.app_env == "production":
            if self.enable_demo_seed:
                raise ValueError("Üretim ortamında ENABLE_DEMO_SEED kapalı olmalıdır.")
            if not self.session_cookie_secure:
                raise ValueError("Üretim ortamında SESSION_COOKIE_SECURE=true zorunludur.")
            for secret_name, val in [
                ("SESSION_SECRET", self.session_secret),
                ("TOKEN_ENCRYPTION_KEY", self.token_encryption_key),
                ("DEVICE_TOKEN_PEPPER", self.device_token_pepper),
            ]:
                if "CHANGE_ME" in val or len(val) < 24:
                    raise ValueError(f"Üretim ortamında {secret_name} güvenli değerle ayarlanmalıdır.")
            if self.storage_mode == "s3" and (not self.s3_bucket or not self.s3_access_key):
                raise ValueError("STORAGE_MODE=s3 için S3_BUCKET ve erişim anahtarları zorunludur.")
        return self

    @property
    def origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def resolved_storage_dir(self) -> Path:
        p = Path(self.storage_local_dir)
        if not p.is_absolute():
            p = (ROOT_DIR / p).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()

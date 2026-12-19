"""Application configuration loaded from environment variables and optional .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(env_path: Path) -> None:
    """Populate os.environ from a .env file without overriding already-set variables."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


BASE_DIR = Path(__file__).resolve().parent.parent
_load_dotenv(BASE_DIR / ".env")


def _as_bool(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Immutable application settings."""

    app_name: str = os.getenv("APP_NAME", "ComplianceFlow SaaS")
    app_env: str = os.getenv("APP_ENV", "development")
    secret_key: str = os.getenv("SECRET_KEY", "dev-insecure-secret-change-me-in-prod-32bytes")
    access_token_expire_minutes: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "720"))
    seed_demo_data: bool = _as_bool(os.getenv("SEED_DEMO_DATA"), True)

    database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'data' / 'compliance_saas.db').as_posix()}")
    storage_backend: str = os.getenv("STORAGE_BACKEND", "local")
    storage_root: Path = Path(os.getenv("STORAGE_ROOT", str(BASE_DIR / "data" / "compliance_docs")))
    s3_endpoint_url: str = os.getenv("S3_ENDPOINT_URL", "")
    s3_bucket: str = os.getenv("S3_BUCKET", "compliance-docs")
    s3_access_key: str = os.getenv("S3_ACCESS_KEY", "")
    s3_secret_key: str = os.getenv("S3_SECRET_KEY", "")
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "20"))
    login_rate_limit_max: int = int(os.getenv("LOGIN_RATE_LIMIT_MAX", "10"))
    login_rate_limit_window_sec: int = int(os.getenv("LOGIN_RATE_LIMIT_WINDOW_SEC", "300"))

    scheduler_enabled: bool = _as_bool(os.getenv("SCHEDULER_ENABLED"), True)
    reminder_morning_hour: int = int(os.getenv("REMINDER_MORNING_HOUR", "8"))
    reminder_morning_minute: int = int(os.getenv("REMINDER_MORNING_MINUTE", "30"))
    reminder_afternoon_hour: int = int(os.getenv("REMINDER_AFTERNOON_HOUR", "15"))
    reminder_afternoon_minute: int = int(os.getenv("REMINDER_AFTERNOON_MINUTE", "0"))

    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_use_tls: bool = _as_bool(os.getenv("SMTP_USE_TLS"), True)
    smtp_from_email: str = os.getenv("SMTP_FROM_EMAIL", "compliance@complianceflow.local")
    smtp_from_name: str = os.getenv("SMTP_FROM_NAME", "ComplianceFlow Alerts")
    app_base_url: str = os.getenv("APP_BASE_URL", "http://localhost:8000")


settings = Settings()

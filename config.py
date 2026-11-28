"""Application configuration loaded from environment variables."""

import os
from urllib.parse import urlparse
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def normalize_supabase_url(raw_url: str | None) -> str:
    """Extract base Supabase project origin even if /rest/v1 or /storage/v1 was pasted."""
    url = (raw_url or "").strip().rstrip("/")
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return url


def normalize_database_url(raw_url: str | None) -> str:
    """Normalize PostgreSQL URLs for SQLAlchemy + psycopg2; default to local SQLite for dev."""
    if not raw_url:
        return f"sqlite:///{(BASE_DIR / 'instance' / 'dev.db').as_posix()}"
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql+psycopg2://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    """Base configuration shared across environments."""

    FLASK_ENV = os.environ.get("FLASK_ENV", "development")
    IS_PRODUCTION = FLASK_ENV == "production"

    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-insecure-secret-change-me"

    SQLALCHEMY_DATABASE_URI = normalize_database_url(os.environ.get("DATABASE_URL"))
    WTF_CSRF_ENABLED = _as_bool(os.environ.get("WTF_CSRF_ENABLED"), default=True)
    # Allow API clients (curl/Postman/httpx) over HTTPS with valid X-CSRFToken and no Referer header
    WTF_CSRF_SSL_STRICT = False

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _as_bool(
        os.environ.get("SESSION_COOKIE_SECURE"), default=IS_PRODUCTION
    )

    MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "5"))
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024

    STORAGE_BACKEND = os.environ.get(
        "STORAGE_BACKEND", "supabase" if IS_PRODUCTION else "local"
    ).lower()
    SUPABASE_URL = normalize_supabase_url(os.environ.get("SUPABASE_URL"))
    SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    SUPABASE_STORAGE_BUCKET = os.environ.get("SUPABASE_STORAGE_BUCKET", "purchase-orders")
    SIGNED_URL_TTL_SECONDS = int(os.environ.get("SIGNED_URL_TTL_SECONDS", "300"))
    LOCAL_STORAGE_DIR = os.environ.get(
        "LOCAL_STORAGE_DIR", str(BASE_DIR / "local_storage")
    )

    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
    BCRYPT_ROUNDS = int(os.environ.get("BCRYPT_ROUNDS", "12"))
    RATE_LIMIT_ENABLED = _as_bool(os.environ.get("RATE_LIMIT_ENABLED"), default=True)
    SERVE_REACT_SPA = _as_bool(os.environ.get("SERVE_REACT_SPA"), default=True)
    NVIDIA_API_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()
    NVIDIA_OCR_ENABLED = _as_bool(os.environ.get("NVIDIA_OCR_ENABLED"), default=False)
    NVIDIA_OCR_TIMEOUT_SECONDS = float(
        os.environ.get("NVIDIA_OCR_TIMEOUT_SECONDS", "22")
    )
    NVIDIA_LLM_ENABLED = _as_bool(os.environ.get("NVIDIA_LLM_ENABLED"), default=True)
    NVIDIA_LLM_MODEL = os.environ.get(
        "NVIDIA_LLM_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b"
    ).strip()

    # Demo credential defaults (used only by seed script when env vars are set or in dev)
    DEMO_CREATOR1_PASSWORD = os.environ.get("DEMO_CREATOR1_PASSWORD", "PepCreator1!2026")
    DEMO_CREATOR2_PASSWORD = os.environ.get("DEMO_CREATOR2_PASSWORD", "PepCreator2!2026")
    DEMO_APPROVER1_PASSWORD = os.environ.get("DEMO_APPROVER1_PASSWORD", "PepApprover1!2026")
    DEMO_LEAD1_PASSWORD = os.environ.get("DEMO_LEAD1_PASSWORD", "PepLead1!2026")
    DEMO_ADMIN1_PASSWORD = os.environ.get("DEMO_ADMIN1_PASSWORD", "PepAdmin1!2026")


class TestingConfig(Config):
    """Configuration for automated pytest runs (isolated from local .env)."""

    TESTING = True
    IS_PRODUCTION = False
    SECRET_KEY = "pytest-secret-key"
    SESSION_COOKIE_SECURE = False
    WTF_CSRF_ENABLED = True
    STORAGE_BACKEND = "local"
    BCRYPT_ROUNDS = 4
    SERVE_REACT_SPA = False
    NVIDIA_API_KEY = ""
    NVIDIA_OCR_ENABLED = False
    NVIDIA_LLM_ENABLED = False
    NVIDIA_OCR_TIMEOUT_SECONDS = 5.0
    DEMO_CREATOR1_PASSWORD = "TestCreator1!2026"
    DEMO_CREATOR2_PASSWORD = "TestCreator2!2026"
    DEMO_APPROVER1_PASSWORD = "TestApprover1!2026"
    DEMO_LEAD1_PASSWORD = "TestLead1!2026"
    DEMO_ADMIN1_PASSWORD = "TestAdmin1!2026"
    RATE_LIMIT_ENABLED = False

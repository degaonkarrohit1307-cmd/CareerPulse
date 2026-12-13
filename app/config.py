"""Configuration. Every secret and URL comes from environment variables (or a local .env)."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def normalise_database_url(url: str | None) -> str | None:
    """Render/Heroku hand out `postgres://`, which SQLAlchemy 2.x no longer accepts."""
    if not url:
        return None
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class BaseConfig:
    APP_ENV = "development"
    SECRET_KEY = os.environ.get("SECRET_KEY") or None
    # None -> create_app falls back to SQLite inside the instance folder.
    SQLALCHEMY_DATABASE_URI = normalise_database_url(os.environ.get("DATABASE_URL"))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = _int_env("MAX_UPLOAD_MB", 5) * 1024 * 1024
    MAX_IMPORT_ROWS = _int_env("MAX_IMPORT_ROWS", 20000)
    SKILL_DICTIONARY_EXTRA = os.environ.get("SKILL_DICTIONARY_EXTRA") or None
    DEMO_CSV_PATH = str(BASE_DIR / "data" / "demo_jobs.csv")
    TEMPLATE_CSV_PATH = str(BASE_DIR / "data" / "jobs_template.csv")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    WTF_CSRF_TIME_LIMIT = 7200
    PAGE_SIZE = 20
    AUTO_CREATE_TABLES = False
    ALLOW_REGISTRATION = os.environ.get("ALLOW_REGISTRATION", "1") != "0"


class DevelopmentConfig(BaseConfig):
    pass


class ProductionConfig(BaseConfig):
    APP_ENV = "production"
    # Override with SESSION_COOKIE_SECURE=0 if you run production mode over plain http locally.
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "1") != "0"


class TestingConfig(BaseConfig):
    APP_ENV = "testing"
    TESTING = True
    SECRET_KEY = "testing-only-not-a-real-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    AUTO_CREATE_TABLES = True
    LOGIN_DISABLED_FOR_TESTS = False


CONFIGS = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}


def get_config(name: str | None = None):
    name = (name or os.environ.get("APP_ENV") or "development").lower()
    return CONFIGS.get(name, DevelopmentConfig)

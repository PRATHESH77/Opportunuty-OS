from functools import lru_cache
from pathlib import Path
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"


def normalize_database_url(url: str | None) -> str:
    """Normalize PostgreSQL URLs to SQLAlchemy's Psycopg 3 driver (`postgresql+psycopg://`).

    Falls back to local SQLite when DATABASE_URL is empty in non-production environments.
    """
    raw = (url or "").strip()
    if not raw:
        return "sqlite:///./opportunityos.db"
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://"):]
    return raw


class Settings(BaseSettings):
    """Server-side configuration. Secrets are read from backend/.env and never exposed."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        extra="ignore",
        case_sensitive=False,
    )

    APP_NAME: str = "OpportunityOS"
    ENV: str = "development"
    API_PREFIX: str = "/api/v1"

    DATABASE_URL: str = "sqlite:///./opportunityos.db"
    SUPABASE_DB_URL: str = ""
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_RECYCLE: int = 1800
    DB_CONNECT_TIMEOUT: int = 10
    DB_SSL_MODE: str = ""

    SECRET_KEY: str = "dev-only-insecure-key-change-me"
    JWT_SECRET_KEY: str = "dev-only-insecure-jwt-key-change-me"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = 60
    REFRESH_TOKEN_DAYS: int = 14
    COOKIE_SECURE: bool = False
    COOKIE_DOMAIN: str | None = None
    FRONTEND_URL: str = "http://localhost:3000"

    # OpenAI (or OpenAI-compatible) LLM provider
    LLM_PROVIDER: str = ""
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    LLM_BASE_URL: str = "https://api.openai.com/v1"

    # Google Gemini native API provider
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = ""
    GEMINI_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta"

    OLOSTEP_API_KEY: str = ""
    CRUSTDATA_API_KEY: str = ""

    KEPLOY_CONFIGURATION: str = ""

    HTTP_TIMEOUT_SECONDS: float = 20.0
    MAX_AGENT_RETRIES: int = 2
    WORKER_POLL_INTERVAL: float = 5.0
    RATE_LIMIT_PER_MINUTE: int = 120

    @model_validator(mode="after")
    def validate_production_settings(self):
        if not (self.DATABASE_URL or "").strip() and (self.SUPABASE_DB_URL or "").strip():
            self.DATABASE_URL = self.SUPABASE_DB_URL.strip()
        self.DATABASE_URL = normalize_database_url(self.DATABASE_URL)
        if self.ENV.lower() == "production":
            insecure_defaults = (
                "dev-only-insecure-key-change-me",
                "dev-only-insecure-jwt-key-change-me",
                "replace-with-a-long-random-value",
                "replace-with-a-separate-long-random-value",
            )
            if self.SECRET_KEY in insecure_defaults or len(self.SECRET_KEY) < 32:
                raise ValueError("SECRET_KEY must be a unique random string of at least 32 characters in production.")
            if self.JWT_SECRET_KEY in insecure_defaults or len(self.JWT_SECRET_KEY) < 32:
                raise ValueError("JWT_SECRET_KEY must be a unique random string of at least 32 characters in production.")
            if self.SECRET_KEY == self.JWT_SECRET_KEY:
                raise ValueError("SECRET_KEY and JWT_SECRET_KEY must be distinct in production.")
            if self.DATABASE_URL.startswith("sqlite"):
                raise ValueError("Production deployments must use PostgreSQL (set DATABASE_URL).")
            if self.FRONTEND_URL.strip() == "*":
                raise ValueError("FRONTEND_URL cannot be '*' when credentials are enabled.")
        return self

    @property
    def normalized_database_url(self) -> str:
        return normalize_database_url(self.DATABASE_URL)

    @property
    def is_sqlite(self) -> bool:
        return self.normalized_database_url.startswith("sqlite")

    @property
    def is_postgres(self) -> bool:
        return self.normalized_database_url.startswith("postgresql")

    @property
    def openai_configured(self) -> bool:
        return bool(self.LLM_API_KEY and self.LLM_MODEL)

    @property
    def gemini_configured(self) -> bool:
        return bool(self.GEMINI_API_KEY and (self.GEMINI_MODEL or "gemini-2.5-flash"))

    @property
    def llm_configured(self) -> bool:
        return self.openai_configured or self.gemini_configured


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

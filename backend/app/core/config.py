from decimal import Decimal
import json
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=str(_BACKEND_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "Sai SmartRetail"
    APP_ENV: str = "development"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api"

    # Single-store bootstrap defaults.
    # WARNING: Change DEFAULT_MANAGER_PASSWORD before any public deployment!
    STORE_NAME: str = "Sai SmartRetail"
    STORE_SLUG: str = "sai-smartretail"
    DEFAULT_MANAGER_NAME: str = "Store Manager"
    DEFAULT_MANAGER_EMAIL: str = "manager@sairetail.com"
    DEFAULT_MANAGER_PASSWORD: str = "Manager@123"

    DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5432/smartretail"

    # Auth / JWT settings loaded from .env
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    FRONTEND_URL: Optional[str] = None
    BACKEND_CORS_ORIGINS: List[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Local image upload storage settings (swappable to Cloudflare R2 later)
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE_BYTES: int = 5 * 1024 * 1024  # 5 MB

    # E-commerce delivery & reservation settings
    DELIVERY_FEE: Decimal = Decimal("40.00")
    FREE_DELIVERY_THRESHOLD: Decimal = Decimal("500.00")
    ORDER_RESERVATION_TIMEOUT_MINUTES: int = 15

    # Store timezone & Inventory Monitoring Agent scheduler
    STORE_TIMEZONE: str = "Asia/Kolkata"
    INVENTORY_AGENT_INTERVAL_MINUTES: int = 5
    ENABLE_SCHEDULER: bool = True

    # Product Catalog & external barcode lookup
    ENABLE_EXTERNAL_BARCODE_LOOKUP: bool = True
    BARCODE_LOOKUP_USER_AGENT_EMAIL: str = "contact@sairetail.com"
    BARCODE_LOOKUP_TIMEOUT_SECONDS: float = 3.0
    CATALOG_IMPORT_MAX_BYTES: int = 20 * 1024 * 1024  # 20 MB

    # Advisory AI / LLM narrative settings (keys stay in .env only; never exposed to frontend)
    LLM_PROVIDER: str = "none"  # granite | anthropic | none
    LLM_TIMEOUT_SECONDS: float = 12.0
    WATSONX_API_KEY: Optional[str] = None
    WATSONX_PROJECT_ID: Optional[str] = None
    WATSONX_URL: str = "https://us-south.ml.cloud.ibm.com"
    WATSONX_MODEL_ID: str = "ibm/granite-3-8b-instruct"
    ANTHROPIC_API_KEY: Optional[str] = None
    ANTHROPIC_MODEL: str = "claude-3-5-sonnet-latest"

    # Razorpay TEST mode credentials (loaded from .env only; never hardcode secrets)
    RAZORPAY_KEY_ID: Optional[str] = None
    RAZORPAY_KEY_SECRET: Optional[str] = None
    RAZORPAY_WEBHOOK_SECRET: Optional[str] = None

    # Google OAuth 2.0 (customers only; secret never exposed to frontend)
    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_JAVASCRIPT_ORIGIN: str = "http://localhost:5173"
    GOOGLE_REDIRECT_URI: str = "http://127.0.0.1:8001/api/auth/google/callback"

    # SMTP Email Notifications (App Password stays in .env only; never logged or exposed)
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USERNAME: Optional[str] = None
    SMTP_APP_PASSWORD: Optional[str] = None
    MAIL_FROM_NAME: str = "Sai SmartRetail"

    # Supabase Storage for product images (secret key stays on backend only; DB remains Aiven PostgreSQL)
    SUPABASE_URL: Optional[str] = None
    SUPABASE_SECRET_KEY: Optional[str] = None
    SUPABASE_SERVICE_ROLE_KEY: Optional[str] = None  # optional legacy alias
    SUPABASE_BUCKET: str = "product-images"
    SUPABASE_STORAGE_BUCKET: Optional[str] = None  # optional legacy alias

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | List[str]) -> List[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                return json.loads(stripped)
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        return value

    @field_validator("DATABASE_URL", mode="after")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        # Neon connection strings often start with postgres:// or postgresql://;
        # normalize them to use the psycopg v3 SQLAlchemy driver.
        if value.startswith("postgres://"):
            return value.replace("postgres://", "postgresql+psycopg://", 1)
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value

    @property
    def cors_origins(self) -> List[str]:
        """Combine configured CORS origins with FRONTEND_URL if provided."""
        origins = list(self.BACKEND_CORS_ORIGINS)
        if self.FRONTEND_URL:
            cleaned = self.FRONTEND_URL.rstrip("/")
            if cleaned and cleaned not in origins:
                origins.append(cleaned)
        return origins


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()


settings = get_settings()

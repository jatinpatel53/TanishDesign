"""Typed, validated configuration. The app refuses to start on a bad config."""

from functools import lru_cache
from typing import Literal

from pydantic import EmailStr, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["local", "test", "dev", "staging", "production"]
HOSTED_ENVS: frozenset[str] = frozenset({"dev", "staging", "production"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: AppEnv = "local"
    app_secret_key: SecretStr = Field(min_length=32)
    database_url: SecretStr
    platform_owner_email: EmailStr | None = None
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=2, ge=0, le=50)

    gcp_project_id: str = "local-dev"
    # Where uploaded and generated files live: Google Cloud Storage (or its emulator), or a
    # folder on this machine when self-hosting (ADR-0003). Local files are served by the API
    # through short-lived signed links, the same way GCS signed URLs work.
    storage_backend: Literal["gcs", "local"] = "gcs"
    local_storage_dir: str = "/data/files"
    gcs_bucket_files: str = "tsdc-local-files"
    gcs_emulator_host: str | None = None
    # Emulator URL as the browser sees it (compose: API uses gcs:4443, browser localhost:4443).
    gcs_emulator_public_url: str | None = None
    upload_url_ttl_minutes: int = Field(default=15, ge=1, le=60)
    download_url_ttl_minutes: int = Field(default=5, ge=1, le=60)

    tasks_backend: Literal["inline", "cloud_tasks"] = "inline"
    tasks_queue: str | None = None

    # Payments: "test" is the built-in provider for local work; "razorpay" is the real one
    # (open decision 4). Razorpay keys are entered by the owner, never committed.
    payment_provider: Literal["test", "razorpay"] = "test"
    payment_webhook_secret: SecretStr | None = None
    payment_webhook_tolerance_seconds: int = Field(default=300, ge=30, le=3600)
    razorpay_key_id: str | None = None
    razorpay_key_secret: SecretStr | None = None
    razorpay_api_base: str = "https://api.razorpay.com/v1"
    # Razorpay retries a failed webhook for about a day; older deliveries are refused.
    razorpay_max_event_age_hours: int = Field(default=72, ge=1, le=168)

    # Only when every request arrives through Cloudflare (the self-hosted tunnel): take the
    # visitor's address from CF-Connecting-IP. Anywhere else that header could be forged.
    trust_cf_connecting_ip: bool = False

    cors_origins: list[str] = ["http://localhost:3000"]
    public_app_url: str = "http://localhost:3000"
    log_level: str = "INFO"

    session_ttl_hours: int = Field(default=168, ge=1, le=720)  # absolute lifetime
    session_idle_hours: int = Field(default=24, ge=1, le=720)  # sign out after inactivity
    login_max_failures_per_email: int = 5
    login_max_failures_per_ip: int = 50
    login_window_minutes: int = 15

    @property
    def cookie_secure(self) -> bool:
        return self.is_hosted

    @property
    def is_hosted(self) -> bool:
        return self.app_env in HOSTED_ENVS

    @model_validator(mode="after")
    def _check_hosted_rules(self) -> "Settings":
        if self.is_hosted:
            if self.platform_owner_email is None:
                raise ValueError("PLATFORM_OWNER_EMAIL is required in hosted environments")
            if self.gcs_emulator_host:
                raise ValueError("GCS_EMULATOR_HOST must not be set in hosted environments")
            needs_gcp = self.storage_backend == "gcs" or self.tasks_backend == "cloud_tasks"
            if needs_gcp and self.gcp_project_id == "local-dev":
                raise ValueError("GCP_PROJECT_ID must be set in hosted environments")
            if "localhost" in self.public_app_url or not self.public_app_url.startswith("https://"):
                raise ValueError("PUBLIC_APP_URL must be the https:// site address when hosted")
            if any("localhost" in o for o in self.cors_origins):
                raise ValueError("CORS_ORIGINS must not include localhost in hosted environments")
        if self.app_env == "production" and self.payment_provider == "test":
            raise ValueError("The test payment provider must not run in production")
        if self.payment_provider == "razorpay":
            missing = [
                n
                for n, v in (
                    ("RAZORPAY_KEY_ID", self.razorpay_key_id),
                    ("RAZORPAY_KEY_SECRET", self.razorpay_key_secret),
                    ("PAYMENT_WEBHOOK_SECRET", self.payment_webhook_secret),
                )
                if not v
            ]
            if missing:
                raise ValueError(f"PAYMENT_PROVIDER=razorpay needs {', '.join(missing)}")
            live = (self.razorpay_key_id or "").startswith("rzp_live_")
            if live and self.app_env != "production":
                raise ValueError("Razorpay live keys may only be used in production")
            if self.app_env == "production" and not live:
                raise ValueError("Production needs Razorpay live keys (rzp_live_...)")
        if self.tasks_backend == "cloud_tasks" and not self.tasks_queue:
            raise ValueError("TASKS_QUEUE is required when TASKS_BACKEND=cloud_tasks")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment

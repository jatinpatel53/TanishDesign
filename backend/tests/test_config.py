import pytest
from pydantic import ValidationError

from app.core.config import Settings

BASE = {
    "app_secret_key": "x" * 32,
    "database_url": "postgresql+psycopg://u:p@/db?host=/cloudsql/p:asia-south1:i",
}


def test_short_secret_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(**{**BASE, "app_secret_key": "short"})


def test_hosted_env_rejects_emulator_and_localhost() -> None:
    with pytest.raises(ValidationError):
        Settings(**BASE, app_env="production", gcp_project_id="p", gcs_emulator_host="http://x")
    with pytest.raises(ValidationError):
        Settings(**BASE, app_env="staging", gcp_project_id="p")  # default CORS is localhost


def test_hosted_env_ok() -> None:
    s = Settings(
        **BASE,
        app_env="dev",
        platform_owner_email="owner@example.com",
        gcp_project_id="tsdc-dev",
        gcs_emulator_host=None,  # ignore GCS_EMULATOR_HOST from a docker compose environment
        cors_origins=["https://tsdc-web-abc.a.run.app"],
        public_app_url="https://tsdc-web-abc.a.run.app",
    )
    assert s.is_hosted


def test_self_hosted_production() -> None:
    """ADR-0003: local file storage needs no Google Cloud project; Razorpay live is required."""
    site = "https://app.example.com"
    ok = {
        **BASE,
        "app_env": "production",
        "platform_owner_email": "owner@example.com",
        "gcs_emulator_host": None,
        "storage_backend": "local",
        "cors_origins": [site],
        "public_app_url": site,
        "payment_provider": "razorpay",
        "razorpay_key_id": "rzp_live_FAKE",
        "razorpay_key_secret": "s",
        "payment_webhook_secret": "w",
    }
    assert Settings(**ok).cookie_secure
    with pytest.raises(ValidationError, match="PUBLIC_APP_URL"):
        Settings(**{**ok, "public_app_url": "http://localhost:3000"})
    with pytest.raises(ValidationError, match="GCP_PROJECT_ID"):
        Settings(**{**ok, "storage_backend": "gcs"})
    with pytest.raises(ValidationError, match="test payment provider"):
        Settings(**{**ok, "payment_provider": "test"})


def test_cloud_tasks_requires_queue() -> None:
    with pytest.raises(ValidationError):
        Settings(**BASE, tasks_backend="cloud_tasks")


def test_hosted_environment_requires_platform_owner_email() -> None:
    with pytest.raises(ValidationError, match="PLATFORM_OWNER_EMAIL"):
        Settings(
            **BASE,
            app_env="dev",
            platform_owner_email=None,
            gcp_project_id="tsdc-dev",
            gcs_emulator_host=None,
            cors_origins=["https://tsdc.example.com"],
            public_app_url="https://tsdc.example.com",
        )

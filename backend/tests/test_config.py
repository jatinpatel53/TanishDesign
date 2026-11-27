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
        gcp_project_id="tsdc-dev",
        gcs_emulator_host=None,  # ignore GCS_EMULATOR_HOST from a docker compose environment
        cors_origins=["https://tsdc-web-abc.a.run.app"],
    )
    assert s.is_hosted


def test_cloud_tasks_requires_queue() -> None:
    with pytest.raises(ValidationError):
        Settings(**BASE, tasks_backend="cloud_tasks")

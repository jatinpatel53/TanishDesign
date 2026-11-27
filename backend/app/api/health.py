from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app import __version__
from app.db.session import get_engine

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness: the process is up. No dependency checks."""
    return {"status": "ok", "version": __version__}


@router.get("/readyz")
def readyz(response: Response) -> dict[str, object]:
    """Readiness: dependencies reachable and schema migrated."""
    checks: dict[str, str] = {}
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            checks["database"] = "ok"
            checks["migration"] = str(rev) if rev else "none"
    except Exception:  # noqa: BLE001 - readiness must never raise
        checks["database"] = "unavailable"
    ready = checks.get("database") == "ok" and checks.get("migration") not in (None, "none")
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ready" if ready else "not_ready", "checks": checks}

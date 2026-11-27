"""Read-only audit log for the active organization. Owners and admins only."""

import base64
import binascii
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import and_, or_, select

from app.api.errors import AppError
from app.audit.service import ACTIONS
from app.auth.deps import DbDep
from app.db.models import AuditEvent, User
from app.tenancy.context import ManagerDep

router = APIRouter(prefix="/api/v1/organization", tags=["audit"])


class AuditActorOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str


class AuditEventOut(BaseModel):
    id: uuid.UUID
    action: str
    resource_type: str
    resource_id: uuid.UUID | None
    actor: AuditActorOut | None
    request_id: str | None
    metadata: dict[str, Any]
    created_at: datetime


class AuditPageOut(BaseModel):
    items: list[AuditEventOut]
    next_cursor: str | None


def _encode_cursor(ev: AuditEvent) -> str:
    raw = f"{ev.created_at.isoformat()}|{ev.id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        ts, eid = raw.split("|", 1)
        return datetime.fromisoformat(ts), uuid.UUID(eid)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise AppError(422, "invalid_cursor", "The cursor is not valid") from exc


@router.get("/audit-events")
def list_audit_events(
    tenant: ManagerDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
    action: str | None = None,
) -> AuditPageOut:
    """Newest first. Pass next_cursor back as cursor for the next page."""
    q = (
        select(AuditEvent, User)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .where(AuditEvent.organization_id == tenant.organization_id)
    )
    if action is not None:
        if action not in ACTIONS:
            raise AppError(422, "invalid_action", "Unknown action filter")
        q = q.where(AuditEvent.action == action)
    if cursor is not None:
        ts, eid = _decode_cursor(cursor)
        q = q.where(
            or_(
                AuditEvent.created_at < ts,
                and_(AuditEvent.created_at == ts, AuditEvent.id < eid),
            )
        )
    rows = db.execute(
        q.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit + 1)
    ).all()
    page = rows[:limit]
    items = [
        AuditEventOut(
            id=ev.id,
            action=ev.action,
            resource_type=ev.resource_type,
            resource_id=ev.resource_id,
            actor=AuditActorOut(user_id=u.id, email=u.email, full_name=u.full_name) if u else None,
            request_id=ev.request_id,
            metadata=ev.metadata_,
            created_at=ev.created_at,
        )
        for ev, u in page
    ]
    next_cursor = _encode_cursor(page[-1][0]) if len(rows) > limit else None
    return AuditPageOut(items=items, next_cursor=next_cursor)

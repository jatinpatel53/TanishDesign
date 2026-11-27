"""Opaque keyset cursors over (created_at, id), newest first."""

import base64
import binascii
import uuid
from datetime import datetime

from app.api.errors import AppError


def encode_cursor(created_at: datetime, row_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{row_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        ts, rid = raw.split("|", 1)
        return datetime.fromisoformat(ts), uuid.UUID(rid)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise AppError(422, "invalid_cursor", "The cursor is not valid") from exc

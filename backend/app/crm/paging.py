"""Keyset cursors over (lower(name), id), for lists sorted A to Z."""

import base64
import binascii
import json
import uuid

from app.api.errors import AppError


def name_cursor(name: str, row_id: uuid.UUID) -> str:
    raw = json.dumps([name.lower(), str(row_id)]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def read_name_cursor(cursor: str) -> tuple[str, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        name, rid = json.loads(raw)
        return str(name), uuid.UUID(rid)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise AppError(422, "invalid_cursor", "The cursor is not valid") from exc

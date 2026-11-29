import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.api.schemas import StrictIn


class ImportIn(StrictIn):
    file_id: uuid.UUID


class ImportOut(BaseModel):
    id: uuid.UUID
    kind: str
    status: Literal["previewed", "failed", "published", "cancelled", "expired"]
    filename: str
    file_sha256: str | None
    importer_version: str
    columns: list[str]
    total_rows: int
    valid_rows: int
    error_rows: int
    duplicate_rows: int
    created_rows: int
    error: str | None
    created_by: uuid.UUID | None
    created_at: datetime
    published_by: uuid.UUID | None
    published_at: datetime | None


class ImportPageOut(BaseModel):
    items: list[ImportOut]
    next_cursor: str | None


class ImportRowOut(BaseModel):
    row_number: int
    status: Literal["valid", "error", "duplicate", "created"]
    raw: dict[str, str]
    errors: list[str]
    new_manufacturer: bool
    spec_fields: int
    duplicate_of_product_id: uuid.UUID | None
    duplicate_of_row: int | None
    product_id: uuid.UUID | None


class ImportRowPageOut(BaseModel):
    items: list[ImportRowOut]
    next_after: int | None


def row_extra(data: dict[str, Any] | None) -> tuple[bool, int]:
    if not data:
        return False, 0
    return bool(data.get("manufacturer_name") and not data.get("manufacturer_id")), len(
        data.get("specification") or {}
    )

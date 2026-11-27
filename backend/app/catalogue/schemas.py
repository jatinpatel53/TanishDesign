import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.api.schemas import StrictIn


def _blank_to_none(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


class SpecFieldOut(BaseModel):
    key: str
    label: str
    type: str
    unit: str | None
    min: float | None
    max: float | None
    required: bool
    choices: list[str]


class CategoryOut(BaseModel):
    code: str
    name: str
    fields: list[SpecFieldOut]


class ManufacturerIn(StrictIn):
    name: str = Field(min_length=1, max_length=200)
    website_url: str | None = Field(default=None, max_length=500, pattern=r"^https?://")
    country_code: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class ManufacturerOut(BaseModel):
    id: uuid.UUID
    name: str
    website_url: str | None
    country_code: str | None
    scope: Literal["organization", "global"]


class ProductIn(StrictIn):
    category_code: str = Field(min_length=1, max_length=50)
    manufacturer_id: uuid.UUID | None = None
    model: str = Field(min_length=1, max_length=200)
    mpn: str | None = Field(default=None, max_length=100)
    sku: str | None = Field(default=None, max_length=100)
    gtin: str | None = Field(default=None, pattern=r"^[0-9]{8,14}$")
    hsn_code: str | None = Field(default=None, pattern=r"^[0-9]{4,8}$")
    country_of_origin: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")

    @field_validator("mpn", "sku", mode="before")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return _blank_to_none(v)

    @field_validator("model")
    @classmethod
    def _model(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class ProductPatch(StrictIn):
    manufacturer_id: uuid.UUID | None = None
    model: str | None = Field(default=None, min_length=1, max_length=200)
    mpn: str | None = Field(default=None, max_length=100)
    sku: str | None = Field(default=None, max_length=100)
    gtin: str | None = Field(default=None, pattern=r"^[0-9]{8,14}$")
    hsn_code: str | None = Field(default=None, pattern=r"^[0-9]{4,8}$")
    country_of_origin: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")

    @field_validator("mpn", "sku", mode="before")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return _blank_to_none(v)


class VersionPatch(StrictIn):
    specification: dict[str, Any] | None = None
    source_reference: str | None = Field(default=None, max_length=500)
    datasheet_file_id: uuid.UUID | None = None
    effective_from: date | None = None


class ReviewNoteIn(StrictIn):
    note: str | None = Field(default=None, max_length=2000)


class VersionOut(BaseModel):
    id: uuid.UUID
    version_number: int
    status: str
    specification: dict[str, Any]
    missing_required: list[str]
    source_reference: str | None
    datasheet_file_id: uuid.UUID | None
    effective_from: date | None
    effective_to: date | None
    created_by: uuid.UUID | None
    last_edited_by: uuid.UUID | None
    submitted_by: uuid.UUID | None
    submitted_at: datetime | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    review_note: str | None
    created_at: datetime


class VersionSummary(BaseModel):
    id: uuid.UUID
    version_number: int
    status: str


class ProductOut(BaseModel):
    id: uuid.UUID
    scope: Literal["organization", "global"]
    category_code: str
    category_name: str
    manufacturer: ManufacturerOut | None
    model: str
    mpn: str | None
    sku: str | None
    gtin: str | None
    hsn_code: str | None
    country_of_origin: str | None
    lifecycle_status: str
    current_version: VersionSummary | None
    open_version: VersionSummary | None
    created_at: datetime


class ProductDetailOut(ProductOut):
    versions: list[VersionOut]


class ProductPageOut(BaseModel):
    items: list[ProductOut]
    next_cursor: str | None


class ReviewItemOut(BaseModel):
    product: ProductOut
    version: VersionOut

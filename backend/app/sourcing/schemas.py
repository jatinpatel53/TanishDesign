import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, PlainSerializer, field_validator

from app.api.schemas import StrictIn

Availability = Literal[
    "unknown", "in_stock", "limited", "backorder", "out_of_stock", "discontinued"
]
# Exact decimals travel as strings so no client ever rounds a price through a float.
Money = Annotated[Decimal, PlainSerializer(lambda d: format(d.normalize(), "f"), return_type=str)]
Region = Annotated[str, Field(pattern=r"^[A-Z]{2}(-[A-Z0-9]{1,3})?$")]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Price = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=6)]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=4)]


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


class _SupplierFields(StrictIn):
    country_code: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    website_url: str | None = Field(default=None, max_length=500, pattern=r"^https?://")
    contact_email: str | None = Field(
        default=None, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )
    phone: str | None = Field(default=None, max_length=40, pattern=r"^[0-9+()\-. ]{5,40}$")
    gstin: str | None = Field(default=None, pattern=r"^[0-9A-Z]{15}$")
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("website_url", "contact_email", "phone", "gstin", "notes", mode="before")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return _clean(v)


class SupplierIn(_SupplierFields):
    name: str = Field(min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class SupplierPatch(_SupplierFields):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: Literal["active", "inactive"] | None = None


class SupplierOut(BaseModel):
    id: uuid.UUID
    scope: Literal["organization", "global"]
    name: str
    country_code: str | None
    website_url: str | None
    contact_email: str | None
    phone: str | None
    gstin: str | None
    notes: str | None
    status: str
    created_at: datetime


class OfferIn(StrictIn):
    supplier_id: uuid.UUID
    product_id: uuid.UUID
    region_code: Region
    currency_code: Currency
    unit_price: Price
    tax_included: bool = False
    moq: Quantity | None = None
    lead_time_days: int | None = Field(default=None, ge=0, le=3650)
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    availability_status: Availability = "unknown"
    source: str = Field(min_length=1, max_length=500)
    supplier_sku: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("source")
    @classmethod
    def _source(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v

    @field_validator("supplier_sku", "notes", mode="before")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return _clean(v)


class OfferPatch(StrictIn):
    """Only terms that are not the price. A new price is a replacement offer."""

    moq: Quantity | None = None
    lead_time_days: int | None = Field(default=None, ge=0, le=3650)
    valid_to: datetime | None = None
    availability_status: Availability | None = None
    supplier_sku: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("supplier_sku", "notes", mode="before")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return _clean(v)


class ReplaceIn(StrictIn):
    unit_price: Price
    source: str = Field(min_length=1, max_length=500)
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    tax_included: bool | None = None

    @field_validator("source")
    @classmethod
    def _source(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class OfferSupplier(BaseModel):
    id: uuid.UUID
    name: str
    scope: Literal["organization", "global"]


class OfferProduct(BaseModel):
    id: uuid.UUID
    model: str
    manufacturer_name: str | None
    category_name: str
    mpn: str | None


class OfferOut(BaseModel):
    id: uuid.UUID
    supplier: OfferSupplier
    product: OfferProduct
    region_code: str
    currency_code: str
    unit_price: Money
    tax_included: bool
    moq: Money | None
    lead_time_days: int | None
    valid_from: datetime
    valid_to: datetime | None
    state: Literal["current", "scheduled", "expired"]
    availability_status: str
    source: str
    supplier_sku: str | None
    notes: str | None
    replaces_offer_id: uuid.UUID | None
    replaced_by_offer_id: uuid.UUID | None
    created_by: uuid.UUID | None
    created_at: datetime


class OfferPageOut(BaseModel):
    items: list[OfferOut]
    next_cursor: str | None

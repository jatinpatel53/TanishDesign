import uuid
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import BaseModel, Field, PlainSerializer, ValidationInfo, field_validator

from app.api.schemas import StrictIn

CustomerType = Literal["residential", "commercial", "industrial", "institutional", "government"]
CustomerStatus = Literal["active", "archived"]

EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
PHONE = r"^[0-9+()\-. ]{5,40}$"
GSTIN = r"^[0-9A-Z]{15}$"
COUNTRY = r"^[A-Z]{2}$"


def clean(v: object) -> object:
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def required(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("must not be blank")
    return v


class _ContactFields(StrictIn):
    designation: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=320, pattern=EMAIL)
    phone: str | None = Field(default=None, max_length=40, pattern=PHONE)

    @field_validator("designation", "email", "phone", mode="before")
    @classmethod
    def _blank(cls, v: object) -> object:
        return clean(v)


class ContactIn(_ContactFields):
    name: str = Field(min_length=1, max_length=200)
    is_primary: bool = False

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required(v)


class ContactPatch(_ContactFields):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_primary: bool | None = None


class ContactOut(BaseModel):
    id: uuid.UUID
    name: str
    designation: str | None
    email: str | None
    phone: str | None
    is_primary: bool


class _CustomerFields(StrictIn):
    email: str | None = Field(default=None, max_length=320, pattern=EMAIL)
    phone: str | None = Field(default=None, max_length=40, pattern=PHONE)
    gstin: str | None = Field(default=None, pattern=GSTIN)
    address_line1: str | None = Field(default=None, max_length=200)
    address_line2: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator(
        "email",
        "phone",
        "gstin",
        "address_line1",
        "address_line2",
        "city",
        "region",
        "postal_code",
        "notes",
        mode="before",
    )
    @classmethod
    def _blank(cls, v: object, info: ValidationInfo) -> object:
        v = clean(v)
        if isinstance(v, str) and info.field_name == "gstin":
            return v.upper().replace(" ", "")
        return v


class CustomerIn(_CustomerFields):
    name: str = Field(min_length=1, max_length=200)
    customer_type: CustomerType = "residential"
    country_code: str = Field(default="IN", pattern=COUNTRY)
    primary_contact: ContactIn | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required(v)


class CustomerPatch(_CustomerFields):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    customer_type: CustomerType | None = None
    country_code: str | None = Field(default=None, pattern=COUNTRY)
    status: CustomerStatus | None = None


class CustomerSummary(BaseModel):
    id: uuid.UUID
    name: str
    customer_type: CustomerType
    email: str | None
    phone: str | None
    city: str | None
    region: str | None
    status: CustomerStatus
    primary_contact: str | None
    created_at: datetime


class CustomerOut(BaseModel):
    id: uuid.UUID
    name: str
    customer_type: CustomerType
    email: str | None
    phone: str | None
    gstin: str | None
    address_line1: str | None
    address_line2: str | None
    city: str | None
    region: str | None
    postal_code: str | None
    country_code: str
    notes: str | None
    status: CustomerStatus
    created_at: datetime
    updated_at: datetime
    contacts: list[ContactOut]


class CustomerPageOut(BaseModel):
    items: list[CustomerSummary]
    next_cursor: str | None


# ---------------------------------------------------------------- sites
RoofType = Literal["rcc_flat", "metal_sheet", "tiled", "asbestos", "ground", "carport", "other"]
SiteStatus = Literal["active", "archived"]
# Exact decimals travel as strings so no client rounds an engineering value through a float.
Dec = Annotated[Decimal, PlainSerializer(lambda d: format(d.normalize(), "f"), return_type=str)]


def _round(v: object, places: int) -> object:
    if v is None or v == "":
        return None
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation as exc:
        raise ValueError("must be a number") from exc
    if not d.is_finite():
        raise ValueError("must be a number")
    return d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


class _SiteFields(StrictIn):
    address_line1: str | None = Field(default=None, max_length=200)
    address_line2: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)
    utility_name: str | None = Field(default=None, max_length=200)
    grid_connection_type: Literal["lt", "ht"] | None = None
    supply_phase: Literal["single", "three"] | None = None
    sanctioned_load_kw: Decimal | None = Field(default=None, ge=0, le=1_000_000)
    consumer_number: str | None = Field(default=None, max_length=60)
    tariff_category: str | None = Field(default=None, max_length=100)
    monthly_consumption_kwh: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    roof_type: RoofType | None = None
    roof_area_m2: Decimal | None = Field(default=None, ge=0, le=10_000_000)
    building_height_m: Decimal | None = Field(default=None, ge=0, le=1000)
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator(
        "address_line1",
        "address_line2",
        "city",
        "region",
        "postal_code",
        "utility_name",
        "consumer_number",
        "tariff_category",
        "notes",
        "grid_connection_type",
        "supply_phase",
        "roof_type",
        mode="before",
    )
    @classmethod
    def _blank(cls, v: object) -> object:
        return clean(v)

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _coord(cls, v: object) -> object:
        return _round(v, 6)

    @field_validator("sanctioned_load_kw", "monthly_consumption_kwh", mode="before")
    @classmethod
    def _three(cls, v: object) -> object:
        return _round(v, 3)

    @field_validator("roof_area_m2", "building_height_m", mode="before")
    @classmethod
    def _two(cls, v: object) -> object:
        return _round(v, 2)


class SiteIn(_SiteFields):
    name: str = Field(min_length=1, max_length=200)
    country_code: str = Field(default="IN", pattern=COUNTRY)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required(v)


class SitePatch(_SiteFields):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    country_code: str | None = Field(default=None, pattern=COUNTRY)
    status: SiteStatus | None = None


class SiteOut(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str
    name: str
    address_line1: str | None
    address_line2: str | None
    city: str | None
    region: str | None
    postal_code: str | None
    country_code: str | None
    latitude: Dec | None
    longitude: Dec | None
    timezone: str | None
    utility_name: str | None
    grid_connection_type: str | None
    supply_phase: str | None
    sanctioned_load_kw: Dec | None
    consumer_number: str | None
    tariff_category: str | None
    monthly_consumption_kwh: Dec | None
    roof_type: str | None
    roof_area_m2: Dec | None
    building_height_m: Dec | None
    notes: str | None
    status: SiteStatus
    created_at: datetime
    updated_at: datetime


class SitePageOut(BaseModel):
    items: list[SiteOut]
    next_cursor: str | None

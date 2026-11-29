import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator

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

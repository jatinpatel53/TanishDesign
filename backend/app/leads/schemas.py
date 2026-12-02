"""Request and response shapes for leads. Money and sizes travel as exact decimal strings."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from app.api.schemas import StrictIn
from app.crm.project_schemas import SystemType
from app.crm.schemas import EMAIL, PHONE, CustomerType, Dec, RoofType, _round, clean, required

Stage = Literal["new", "contacted", "site_visit", "proposal", "negotiation", "won", "lost"]
OPEN_STAGES: tuple[str, ...] = ("new", "contacted", "site_visit", "proposal", "negotiation")
CLOSED_STAGES: tuple[str, ...] = ("won", "lost")
STAGES: tuple[str, ...] = OPEN_STAGES + CLOSED_STAGES
Priority = Literal["hot", "warm", "cold"]
Source = Literal[
    "web_form",
    "website",
    "referral",
    "walk_in",
    "phone_call",
    "whatsapp",
    "social_media",
    "advertisement",
    "exhibition",
    "partner",
    "existing_customer",
    "other",
]
# What people log by hand; the rest of the activity kinds are written by the app.
ActivityKind = Literal["note", "call", "whatsapp", "email", "meeting", "site_visit"]
CONTACT_KINDS = frozenset({"call", "whatsapp", "email", "meeting", "site_visit"})

_TEXT = (
    "company",
    "phone",
    "email",
    "address",
    "city",
    "region",
    "postal_code",
    "source_detail",
    "requirement",
    "system_type",
    "roof_type",
)
# field -> (decimal places, maximum)
_NUMBERS: dict[str, tuple[int, Decimal]] = {
    "capacity_kwp": (3, Decimal("1000000")),
    "monthly_bill": (2, Decimal("1000000000")),
    "monthly_consumption_kwh": (3, Decimal("100000000")),
    "estimated_value": (2, Decimal("100000000000")),
}


class _LeadFields(StrictIn):
    company: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40, pattern=PHONE)
    email: str | None = Field(default=None, max_length=320, pattern=EMAIL)
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    source_detail: str | None = Field(default=None, max_length=200)
    system_type: SystemType | None = None
    capacity_kwp: Decimal | None = None
    monthly_bill: Decimal | None = None
    monthly_consumption_kwh: Decimal | None = None
    roof_type: RoofType | None = None
    estimated_value: Decimal | None = None
    requirement: str | None = Field(default=None, max_length=4000)
    assigned_to: uuid.UUID | None = None
    next_follow_up_at: datetime | None = None

    @field_validator(*_TEXT, mode="before")
    @classmethod
    def _blank(cls, v: object) -> object:
        return clean(v)

    @field_validator(*_NUMBERS, mode="before")
    @classmethod
    def _num(cls, v: object, info: ValidationInfo) -> object:
        places, hi = _NUMBERS[str(info.field_name)]
        d = _round(v, places)
        if isinstance(d, Decimal):
            if d < 0 or d > hi or (info.field_name == "capacity_kwp" and d == 0):
                low = "more than 0" if info.field_name == "capacity_kwp" else "0 or more"
                raise ValueError(f"must be {low} and at most {hi}")
        return d

    @field_validator("next_follow_up_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("must include a time zone")
        return v


class LeadIn(_LeadFields):
    name: str = Field(min_length=1, max_length=200)
    customer_type: CustomerType = "residential"
    source: Source = "other"
    priority: Priority = "warm"

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required(v)


class LeadPatch(_LeadFields):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    customer_type: CustomerType | None = None
    source: Source | None = None
    priority: Priority | None = None


class StageIn(StrictIn):
    stage: Stage
    lost_reason: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=4000)

    @field_validator("lost_reason", "note", mode="before")
    @classmethod
    def _blank(cls, v: object) -> object:
        return clean(v)


class ActivityIn(StrictIn):
    kind: ActivityKind
    body: str = Field(min_length=1, max_length=4000)
    # Omit to keep the current follow-up; null clears it.
    next_follow_up_at: datetime | None = None

    @field_validator("body")
    @classmethod
    def _body(cls, v: str) -> str:
        return required(v)

    @field_validator("next_follow_up_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("must include a time zone")
        return v


class ConvertIn(StrictIn):
    """Make the customer (or use an existing one), a site at the lead's address, and optionally
    a draft project sized from the lead."""

    customer_id: uuid.UUID | None = None
    create_project: bool = True


class PersonRef(BaseModel):
    id: uuid.UUID
    name: str


class ActivityOut(BaseModel):
    id: uuid.UUID
    kind: str
    body: str | None
    details: dict[str, object]
    created_by: PersonRef | None
    created_at: datetime


class LeadSummary(BaseModel):
    id: uuid.UUID
    number: int
    code: str
    name: str
    company: str | None
    phone: str | None
    email: str | None
    city: str | None
    customer_type: CustomerType
    source: Source
    stage: Stage
    priority: Priority
    capacity_kwp: Dec | None
    estimated_value: Dec | None
    assigned_to: PersonRef | None
    next_follow_up_at: datetime | None
    last_contacted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class LinkRef(BaseModel):
    id: uuid.UUID
    label: str


class LeadOut(LeadSummary):
    address: str | None
    region: str | None
    postal_code: str | None
    source_detail: str | None
    system_type: SystemType | None
    monthly_bill: Dec | None
    monthly_consumption_kwh: Dec | None
    roof_type: RoofType | None
    requirement: str | None
    lost_reason: str | None
    closed_at: datetime | None
    customer: LinkRef | None
    site: LinkRef | None
    project: LinkRef | None
    converted_at: datetime | None
    activities: list[ActivityOut]


class LeadPageOut(BaseModel):
    items: list[LeadSummary]
    total: int
    next_offset: int | None


class BoardColumn(BaseModel):
    stage: Stage
    count: int
    value: Dec
    items: list[LeadSummary]


class BoardOut(BaseModel):
    columns: list[BoardColumn]


class StageCount(BaseModel):
    stage: Stage
    count: int
    value: Dec


class SourceCount(BaseModel):
    source: Source
    leads: int
    won: int


class LeadSummaryOut(BaseModel):
    """Pipeline numbers. The won/lost/by-source figures cover the last 90 days."""

    open: int
    open_value: Dec
    open_kwp: Dec
    overdue: int
    due_today: int
    unassigned: int
    new_this_week: int
    won_90d: int
    lost_90d: int
    win_rate_pct: Dec | None
    stages: list[StageCount]
    sources: list[SourceCount]


class ImportIn(StrictIn):
    csv: str = Field(min_length=1, max_length=2_000_000)
    dry_run: bool = True
    source: Source = "other"


class ImportRowError(BaseModel):
    row: int
    message: str


class ImportOut(BaseModel):
    rows: int
    valid: int
    created: int
    duplicates: int
    errors: list[ImportRowError]
    columns: list[str]


class CaptureOut(BaseModel):
    enabled: bool
    form_key: str
    path: str
    intro: str | None
    assign_to: PersonRef | None


class CaptureIn(StrictIn):
    enabled: bool
    intro: str | None = Field(default=None, max_length=1000)
    assign_to: uuid.UUID | None = None

    @field_validator("intro", mode="before")
    @classmethod
    def _blank(cls, v: object) -> object:
        return clean(v)


class PublicFormOut(BaseModel):
    organization_name: str
    intro: str | None


class PublicEnquiryIn(StrictIn):
    name: str = Field(min_length=1, max_length=200)
    phone: str = Field(max_length=40, pattern=PHONE)
    email: str | None = Field(default=None, max_length=320, pattern=EMAIL)
    city: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    customer_type: CustomerType = "residential"
    monthly_bill: Decimal | None = Field(default=None, ge=0, le=Decimal("1000000000"))
    message: str | None = Field(default=None, max_length=2000)
    # Honeypot: hidden from people, filled in by bots. A filled one is accepted and dropped.
    website: str | None = Field(default=None, max_length=500)

    @field_validator("email", "city", "postal_code", "message", "website", mode="before")
    @classmethod
    def _blank(cls, v: object) -> object:
        return clean(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required(v)

    @field_validator("monthly_bill", mode="before")
    @classmethod
    def _bill(cls, v: object) -> object:
        return _round(v, 2)

"""Request and response shapes for bills of materials. Money is Decimal, sent as strings."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.api.schemas import StrictIn

Unit = Literal["nos", "set", "m", "kg", "lot"]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Qty = Annotated[Decimal, Field(gt=0, le=Decimal("1000000"), max_digits=18, decimal_places=6)]
Rate = Annotated[Decimal, Field(ge=0, le=100, max_digits=7, decimal_places=4)]
Price = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=6)]
Fx = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=8)]


class BomCreateIn(StrictIn):
    """Build a new draft from the revision's roof layout and its newest string check."""

    currency_code: Currency | None = None  # the project's currency when omitted
    region_code: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)


class BomPatchIn(StrictIn):
    lock_version: int
    region_code: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)


class LineIn(StrictIn):
    lock_version: int
    product_id: uuid.UUID
    spec_version_id: uuid.UUID
    quantity: Qty
    unit_code: Unit = "nos"
    notes: str | None = Field(default=None, max_length=500)


class LinePatchIn(StrictIn):
    """Change a draft line. Send only the fields to change; `null` clears a price field."""

    lock_version: int
    quantity: Qty | None = None
    unit_code: Unit | None = None
    spec_version_id: uuid.UUID | None = None
    price_source: Literal["supplier_offer", "manual", "jnm_inventory"] | None = None
    supplier_offer_id: uuid.UUID | None = None
    jnm_item_id: uuid.UUID | None = None
    manual_unit_price: Price | None = None
    manual_currency_code: Currency | None = None
    manual_price_reference: str | None = Field(default=None, max_length=200)
    tax_rate_percent: Rate | None = None
    fx_rate: Fx | None = None
    fx_source: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=500)


class TaxAllIn(StrictIn):
    """Set one tax rate on every line of a category (or every line)."""

    lock_version: int
    tax_rate_percent: Rate
    category_code: str | None = None


class ReleaseIn(StrictIn):
    lock_version: int


class Issue(BaseModel):
    code: str
    message: str
    line_id: uuid.UUID | None = None
    blocking: bool = True


class OfferOption(BaseModel):
    """A supplier offer, or JNM stock (kind jnm_inventory: id is the JNM stock item)."""

    kind: Literal["supplier_offer", "jnm_inventory"] = "supplier_offer"
    id: uuid.UUID
    supplier_name: str
    region_code: str
    currency_code: str
    unit_price: Decimal
    tax_included: bool
    moq: Decimal | None
    lead_time_days: int | None
    availability_status: str
    valid_from: datetime
    valid_to: datetime | None
    source: str
    created_at: datetime
    current: bool
    on_hand: Decimal | None = None  # JNM stock only


class LinePrice(BaseModel):
    """The price as it stands (live for a draft, frozen for a released BOM)."""

    source_type: str
    reference: str | None
    currency_code: str
    unit_price: Decimal
    tax_included: bool
    fx_rate: Decimal | None
    unit_net: Decimal  # in the BOM currency, before tax
    net: Decimal
    tax: Decimal
    gross: Decimal
    valid_to: datetime | None
    captured_at: datetime | None


class Quoted(BaseModel):
    """The chosen unit price as quoted, before tax and exchange; shown even while incomplete."""

    currency_code: str
    unit_price: Decimal
    tax_included: bool
    reference: str | None


class LineOut(BaseModel):
    id: uuid.UUID
    position: int
    product_id: uuid.UUID
    spec_version_id: uuid.UUID
    spec_version_number: int
    spec_version_status: str
    category_code: str
    description: str
    quantity: Decimal
    unit_code: str
    hsn_code: str | None
    origin: str
    provenance: dict[str, object]
    price_source: str | None
    supplier_offer_id: uuid.UUID | None
    jnm_item_id: uuid.UUID | None
    manual_unit_price: Decimal | None
    manual_currency_code: str | None
    manual_price_reference: str | None
    tax_rate_percent: Decimal | None
    fx_rate: Decimal | None
    fx_source: str | None
    notes: str | None
    quoted: Quoted | None
    price: LinePrice | None


class Totals(BaseModel):
    currency_code: str
    net: Decimal
    tax: Decimal
    gross: Decimal
    priced_lines: int
    lines: int
    tax_by_rate: dict[str, Decimal]


class BomSummary(BaseModel):
    id: uuid.UUID
    revision_number: int
    bom_number: int
    status: str
    currency_code: str
    lines: int
    gross: Decimal | None
    created_at: datetime
    released_at: datetime | None


class BomOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    revision_number: int
    bom_number: int
    status: str
    editable: bool
    currency_code: str
    region_code: str | None
    notes: str | None
    lock_version: int
    calculation_run_id: uuid.UUID | None
    supersedes_bom_id: uuid.UUID | None
    created_by_name: str | None
    released_by_name: str | None
    created_at: datetime
    released_at: datetime | None
    lines: list[LineOut]
    totals: Totals
    issues: list[Issue]

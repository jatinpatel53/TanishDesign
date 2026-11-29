"""Request and response shapes for projects and their revisions.

Design assumptions are stored in project_revisions.assumptions as JSON with every number as
a string, so nothing is rounded through a float on the way in or out."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.api.schemas import StrictIn
from app.crm.schemas import Dec, _round, clean

SystemType = Literal["grid_tied", "hybrid", "off_grid"]
ProjectStatus = Literal["draft", "active", "on_hold", "won", "lost", "completed", "archived"]
RevisionStatus = Literal["draft", "engineering_review", "released", "superseded"]
OPEN_PROJECT_STATUSES = ("draft", "active", "on_hold")

# field -> (decimal places, minimum, maximum, default)
ASSUMPTION_RULES: dict[str, tuple[int, Decimal, Decimal, Decimal | None]] = {
    "capacity_kwp": (3, Decimal("0.001"), Decimal("1000000"), None),
    "tilt_deg": (1, Decimal(0), Decimal(90), Decimal("15")),
    "azimuth_deg": (1, Decimal(0), Decimal(360), Decimal("180")),
    "dc_ac_ratio": (2, Decimal("0.5"), Decimal("2"), Decimal("1.2")),
    "specific_yield_kwh_per_kwp": (1, Decimal(100), Decimal(3000), Decimal("1650")),
    "system_losses_pct": (1, Decimal(0), Decimal(60), Decimal("14")),
    "degradation_pct_per_year": (2, Decimal(0), Decimal(5), Decimal("0.5")),
    "tariff_per_kwh": (2, Decimal(0), Decimal(1000), Decimal("8")),
    "tariff_escalation_pct": (1, Decimal(0), Decimal(30), Decimal("3")),
    "capex_per_kwp": (2, Decimal(0), Decimal("100000000"), None),
}


class AssumptionsIn(StrictIn):
    """Every field is optional on the way in; missing ones take the defaults above
    (capacity and capex have no default and stay empty)."""

    capacity_kwp: Decimal | None = None
    tilt_deg: Decimal | None = None
    azimuth_deg: Decimal | None = None
    dc_ac_ratio: Decimal | None = None
    specific_yield_kwh_per_kwp: Decimal | None = None
    system_losses_pct: Decimal | None = None
    degradation_pct_per_year: Decimal | None = None
    tariff_per_kwh: Decimal | None = None
    tariff_escalation_pct: Decimal | None = None
    capex_per_kwp: Decimal | None = None

    @field_validator(*ASSUMPTION_RULES, mode="before")
    @classmethod
    def _num(cls, v: object, info: Any) -> object:  # noqa: ANN401
        places, lo, hi, _ = ASSUMPTION_RULES[info.field_name]
        d = _round(v, places)
        if isinstance(d, Decimal) and not lo <= d <= hi:
            raise ValueError(f"must be between {lo} and {hi}")
        return d

    def to_json(self) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        for name, (_, _, _, default) in ASSUMPTION_RULES.items():
            v = getattr(self, name)
            if v is None and name not in self.model_fields_set:
                v = default
            out[name] = None if v is None else format(v.normalize(), "f")
        return out


class Assumptions(BaseModel):
    capacity_kwp: Dec | None
    tilt_deg: Dec | None
    azimuth_deg: Dec | None
    dc_ac_ratio: Dec | None
    specific_yield_kwh_per_kwp: Dec | None
    system_losses_pct: Dec | None
    degradation_pct_per_year: Dec | None
    tariff_per_kwh: Dec | None
    tariff_escalation_pct: Dec | None
    capex_per_kwp: Dec | None

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Assumptions":
        return cls(**{k: _dec(data.get(k)) for k in ASSUMPTION_RULES})


def _dec(v: object) -> Decimal | None:
    return None if v is None or v == "" else Decimal(str(v))


class Estimate(BaseModel):
    """A first-pass estimate from the assumptions. Not a design: Phase 4 replaces it with
    the engineering calculation, which is what a released proposal quotes."""

    annual_generation_kwh: Dec | None
    monthly_generation_kwh: Dec | None
    lifetime_generation_kwh: Dec | None
    annual_savings: Dec | None
    lifetime_savings: Dec | None
    capex_total: Dec | None
    simple_payback_years: Dec | None
    inverter_ac_kw: Dec | None
    roof_area_needed_m2: Dec | None
    consumption_offset_pct: Dec | None


class ProjectIn(StrictIn):
    site_id: uuid.UUID
    name: str | None = Field(default=None, max_length=200)
    system_type: SystemType = "grid_tied"
    notes: str | None = Field(default=None, max_length=4000)
    assumptions: AssumptionsIn = Field(default_factory=AssumptionsIn)

    @field_validator("name", "notes", mode="before")
    @classmethod
    def _blank(cls, v: object) -> object:
        return clean(v)


class ProjectPatch(StrictIn):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    system_type: SystemType | None = None
    status: ProjectStatus | None = None
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator("notes", mode="before")
    @classmethod
    def _blank(cls, v: object) -> object:
        return clean(v)


class RevisionPatch(StrictIn):
    lock_version: int = Field(ge=1)
    assumptions: AssumptionsIn


class ReleaseIn(StrictIn):
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("note", mode="before")
    @classmethod
    def _blank(cls, v: object) -> object:
        return clean(v)


class RevisionSummary(BaseModel):
    id: uuid.UUID
    revision_number: int
    status: RevisionStatus
    created_by_name: str | None
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    released_at: datetime | None
    released_by_name: str | None
    release_note: str | None


class RevisionOut(RevisionSummary):
    project_id: uuid.UUID
    lock_version: int
    editable: bool
    assumptions: Assumptions
    estimate: Estimate


class ProjectSummary(BaseModel):
    id: uuid.UUID
    number: int
    code: str
    name: str
    system_type: SystemType
    status: ProjectStatus
    capacity_kwp: Dec | None
    customer_id: uuid.UUID
    customer_name: str
    site_id: uuid.UUID
    site_name: str
    site_city: str | None
    created_at: datetime
    updated_at: datetime


class ProjectOut(ProjectSummary):
    notes: str | None
    currency_code: str | None
    site_monthly_consumption_kwh: Dec | None
    site_roof_area_m2: Dec | None
    revisions: list[RevisionSummary]
    current_revision: RevisionOut


class ProjectPageOut(BaseModel):
    items: list[ProjectSummary]
    next_cursor: str | None

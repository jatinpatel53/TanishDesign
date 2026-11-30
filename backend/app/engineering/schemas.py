"""Request and response bodies for engineering checks."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, Field

from app.api.schemas import StrictIn

Temp = Annotated[Decimal, Field(ge=-90, le=150, max_digits=6, decimal_places=2)]


class MpptIn(StrictIn):
    mppt: int = Field(ge=1, le=32)
    modules_per_string: int = Field(ge=1, le=100)
    strings: int = Field(ge=1, le=20)


class ConditionsIn(StrictIn):
    # No defaults: a missing temperature makes the run incomplete, never a guess.
    min_cell_temp_c: Temp | None
    max_cell_temp_c: Temp | None
    note: str | None = Field(default=None, max_length=500)


class StringCheckIn(StrictIn):
    method: str = Field(default="manufacturer_limits", max_length=60)
    inverter_product_id: uuid.UUID
    inverter_spec_version_id: uuid.UUID
    inverter_count: int = Field(default=1, ge=1, le=100)
    mppts: Annotated[list[MpptIn], Field(min_length=1, max_length=32)]
    conditions: ConditionsIn


class FindingOut(BaseModel):
    rule_id: str
    severity: str
    title: str
    explanation: str
    remediation: str | None
    mppt: int | None
    trace: dict[str, Any]


class RunSummary(BaseModel):
    id: uuid.UUID
    revision_number: int
    status: str
    calculation_type: str
    engine_version: str
    ruleset_id: str
    ruleset_version: str
    inverter_name: str | None
    origin: str
    created_by_name: str | None
    created_at: datetime


class RunOut(RunSummary):
    method: str
    request: dict[str, Any]
    input_snapshot: dict[str, Any]
    outputs: dict[str, Any]
    findings: list[FindingOut]
    assumptions: list[str]
    rerun_of: uuid.UUID | None

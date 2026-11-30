"""Typed inputs and results. Numbers are Decimal; unknown values are None, never 0."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

Status = Literal["pass", "warning", "fail", "incomplete", "unsupported"]
Severity = Literal["info", "warning", "fail", "incomplete"]
Source = Literal["catalogue", "user", "layout"]

STATUS_ORDER: dict[str, int] = {"pass": 0, "warning": 1, "incomplete": 2, "fail": 3}


@dataclass(frozen=True)
class Quantity:
    """One input value with its unit and where it came from."""

    value: Decimal | None
    unit: str | None
    source: Source
    ref: str  # e.g. "module.voc_v" or "conditions.min_cell_temp_c"


@dataclass(frozen=True)
class ModuleData:
    name: str
    product_id: str | None
    spec_version_id: str | None
    voc_v: Decimal | None
    isc_a: Decimal | None
    vmp_v: Decimal | None
    imp_a: Decimal | None
    max_system_voltage_v: Decimal | None
    temp_coeff_voc_pct_per_c: Decimal | None
    temp_coeff_isc_pct_per_c: Decimal | None
    temp_coeff_vmp_pct_per_c: Decimal | None
    temp_coeff_pmax_pct_per_c: Decimal | None
    pmax_w: Decimal | None
    bifacial: bool | None


@dataclass(frozen=True)
class InverterData:
    name: str
    product_id: str | None
    spec_version_id: str | None
    max_dc_voltage_v: Decimal | None
    mppt_voltage_min_v: Decimal | None
    mppt_voltage_max_v: Decimal | None
    mppt_count: int | None
    strings_per_mppt: int | None
    max_input_current_per_mppt_a: Decimal | None
    max_short_circuit_current_per_mppt_a: Decimal | None
    rated_ac_power_kw: Decimal | None


@dataclass(frozen=True)
class MpptInput:
    mppt: int  # 1-based input number
    modules_per_string: int
    strings: int


@dataclass(frozen=True)
class Conditions:
    """Cell temperatures for the site, supplied by the designer. There are no defaults."""

    min_cell_temp_c: Decimal | None
    max_cell_temp_c: Decimal | None
    note: str | None = None


@dataclass(frozen=True)
class StringCheckInput:
    method: str  # ruleset method key; only supported ones run
    module: ModuleData
    inverter: InverterData
    inverter_count: int
    mppts: tuple[MpptInput, ...]
    conditions: Conditions
    layout_module_count: int | None = None


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: Severity
    title: str
    explanation: str
    remediation: str | None = None
    mppt: int | None = None
    trace: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Result:
    status: Status
    engine_version: str
    ruleset_id: str
    ruleset_version: str
    outputs: dict[str, Any]
    findings: tuple[Finding, ...]
    assumptions: tuple[str, ...]
    normalized_input: dict[str, Any]

"""Typed specification fields per category.

Rules: a value that is not known is left out (it is never stored as 0 or ""), so "unknown"
always reads as NULL. Unknown keys and wrong types are rejected. Fields marked required must
be known before a version can be sent for review, because engineering checks depend on them."""

import math
from dataclasses import dataclass
from typing import Any, Literal

FieldType = Literal["number", "integer", "text", "enum", "boolean"]


@dataclass(frozen=True)
class SpecField:
    key: str
    label: str
    type: FieldType
    unit: str | None = None
    min: float | None = None
    max: float | None = None
    required: bool = False
    choices: tuple[str, ...] = ()


def num(
    key: str,
    label: str,
    unit: str | None,
    lo: float | None = 0,
    hi: float | None = None,
    req: bool = False,
) -> SpecField:
    return SpecField(key, label, "number", unit, lo, hi, req)


def integer(
    key: str, label: str, lo: float | None = 0, hi: float | None = None, req: bool = False
) -> SpecField:
    return SpecField(key, label, "integer", None, lo, hi, req)


def enum(key: str, label: str, choices: tuple[str, ...], req: bool = False) -> SpecField:
    return SpecField(key, label, "enum", required=req, choices=choices)


def txt(key: str, label: str) -> SpecField:
    return SpecField(key, label, "text")


def flag(key: str, label: str) -> SpecField:
    return SpecField(key, label, "boolean")


_INVERTER_DC = (
    num("max_dc_power_kw", "Max DC input power", "kW"),
    num("max_dc_voltage_v", "Max DC input voltage", "V", req=True),
    num("mppt_voltage_min_v", "MPPT voltage range (min)", "V", req=True),
    num("mppt_voltage_max_v", "MPPT voltage range (max)", "V", req=True),
    num("start_voltage_v", "Start-up voltage", "V"),
    integer("mppt_count", "Number of MPPTs", 1, 32, req=True),
    integer("strings_per_mppt", "Strings per MPPT", 1, 16),
    num("max_input_current_per_mppt_a", "Max input current per MPPT", "A", req=True),
    num("max_short_circuit_current_per_mppt_a", "Max short-circuit current per MPPT", "A"),
)
_INVERTER_AC = (
    num("rated_ac_power_kw", "Rated AC power", "kW", req=True),
    num("max_ac_power_kw", "Max AC power", "kW"),
    num("ac_voltage_v", "Nominal AC voltage", "V", req=True),
    enum("ac_phases", "AC phases", ("single", "three"), req=True),
    num("max_ac_current_a", "Max AC output current", "A"),
    num("max_efficiency_pct", "Max efficiency", "%", 0, 100),
    num("euro_efficiency_pct", "European efficiency", "%", 0, 100),
    txt("ip_rating", "IP rating"),
    num("weight_kg", "Weight", "kg"),
    integer("warranty_years", "Warranty", 0, 50),
)
_ELECTRICAL = (
    num("rated_voltage_v", "Rated voltage", "V"),
    num("rated_current_a", "Rated current", "A"),
    txt("description", "Description"),
)

SPECS: dict[str, tuple[SpecField, ...]] = {
    "pv_module": (
        num("pmax_w", "Maximum power (Pmax)", "W", req=True),
        num("voc_v", "Open-circuit voltage (Voc)", "V", req=True),
        num("isc_a", "Short-circuit current (Isc)", "A", req=True),
        num("vmp_v", "Voltage at Pmax (Vmp)", "V", req=True),
        num("imp_a", "Current at Pmax (Imp)", "A", req=True),
        num("efficiency_pct", "Module efficiency", "%", 0, 40),
        num("temp_coeff_pmax_pct_per_c", "Temperature coefficient of Pmax", "%/°C", -2, 0),
        num("temp_coeff_voc_pct_per_c", "Temperature coefficient of Voc", "%/°C", -2, 0),
        num("temp_coeff_isc_pct_per_c", "Temperature coefficient of Isc", "%/°C", 0, 1),
        num("temp_coeff_vmp_pct_per_c", "Temperature coefficient of Vmp", "%/°C", -2, 0),
        num("noct_c", "NOCT", "°C", 0, 100),
        num("max_system_voltage_v", "Max system voltage", "V", req=True),
        num("max_series_fuse_a", "Max series fuse rating", "A"),
        enum(
            "cell_technology",
            "Cell technology",
            ("mono_perc", "topcon", "hjt", "ibc", "polycrystalline", "thin_film", "other"),
        ),
        integer("cell_count", "Number of cells", 1, 300),
        flag("bifacial", "Bifacial"),
        num("bifaciality_pct", "Bifaciality", "%", 0, 100),
        num("length_mm", "Length", "mm", req=True),
        num("width_mm", "Width", "mm", req=True),
        num("thickness_mm", "Thickness", "mm"),
        num("weight_kg", "Weight", "kg"),
        num("power_tolerance_plus_w", "Positive power tolerance", "W"),
        integer("warranty_product_years", "Product warranty", 0, 50),
        integer("warranty_performance_years", "Performance warranty", 0, 50),
        txt("certifications", "Certifications"),
    ),
    "string_inverter": _INVERTER_DC + _INVERTER_AC,
    "microinverter": (
        num("rated_ac_power_w", "Rated AC power", "W", req=True),
        num("max_dc_voltage_v", "Max DC input voltage", "V", req=True),
        num("mppt_voltage_min_v", "MPPT voltage range (min)", "V", req=True),
        num("mppt_voltage_max_v", "MPPT voltage range (max)", "V", req=True),
        integer("modules_per_unit", "Modules per unit", 1, 8, req=True),
        num("max_input_current_a", "Max input current per module", "A", req=True),
        num("ac_voltage_v", "Nominal AC voltage", "V", req=True),
        enum("ac_phases", "AC phases", ("single", "three"), req=True),
        num("max_efficiency_pct", "Max efficiency", "%", 0, 100),
        integer("warranty_years", "Warranty", 0, 50),
    ),
    "hybrid_inverter": _INVERTER_DC
    + _INVERTER_AC
    + (
        num("battery_voltage_min_v", "Battery voltage range (min)", "V", req=True),
        num("battery_voltage_max_v", "Battery voltage range (max)", "V", req=True),
        num("max_charge_current_a", "Max battery charge current", "A"),
        num("max_discharge_current_a", "Max battery discharge current", "A"),
        enum("battery_type", "Supported battery type", ("lithium", "lead_acid", "both"), req=True),
    ),
    "battery": (
        enum("chemistry", "Chemistry", ("lfp", "nmc", "lead_acid", "other"), req=True),
        num("nominal_voltage_v", "Nominal voltage", "V", req=True),
        num("capacity_ah", "Capacity", "Ah", req=True),
        num("usable_energy_kwh", "Usable energy", "kWh", req=True),
        num("max_charge_current_a", "Max charge current", "A"),
        num("max_discharge_current_a", "Max discharge current", "A"),
        num("depth_of_discharge_pct", "Depth of discharge", "%", 0, 100),
        integer("cycle_life", "Cycle life", 0, 100000),
        num("weight_kg", "Weight", "kg"),
        integer("warranty_years", "Warranty", 0, 50),
    ),
    "mounting_structure": (
        enum(
            "structure_type",
            "Structure type",
            ("roof_rcc", "roof_metal_sheet", "ground", "carport", "other"),
            req=True,
        ),
        enum(
            "material",
            "Material",
            ("galvanised_steel", "aluminium", "stainless_steel", "other"),
            req=True,
        ),
        num("design_wind_speed_mps", "Design wind speed", "m/s"),
        integer("modules_per_table", "Modules per table", 1, 200),
        txt("description", "Description"),
    ),
    "dc_cable": (
        num("cross_section_mm2", "Cross-section", "mm²", req=True),
        enum("conductor", "Conductor", ("copper", "aluminium"), req=True),
        integer("cores", "Cores", 1, 7),
        num("voltage_rating_v", "Voltage rating", "V"),
        num("max_temperature_c", "Max conductor temperature", "°C", 0, 250),
        txt("insulation", "Insulation"),
    ),
    "ac_cable": (
        num("cross_section_mm2", "Cross-section", "mm²", req=True),
        enum("conductor", "Conductor", ("copper", "aluminium"), req=True),
        integer("cores", "Cores", 1, 7, req=True),
        num("voltage_rating_v", "Voltage rating", "V"),
        num("max_temperature_c", "Max conductor temperature", "°C", 0, 250),
        txt("insulation", "Insulation"),
    ),
    "connector": (
        txt("connector_type", "Connector type"),
        num("rated_voltage_v", "Rated voltage", "V"),
        num("rated_current_a", "Rated current", "A"),
        txt("cable_range", "Cable range"),
    ),
    "protection_device": (
        enum(
            "device_type",
            "Device type",
            ("dc_isolator", "ac_isolator", "spd", "fuse", "mcb", "rcd", "mccb"),
            req=True,
        ),
        enum("current_type", "Current type", ("ac", "dc"), req=True),
        num("rated_voltage_v", "Rated voltage", "V", req=True),
        num("rated_current_a", "Rated current", "A"),
        integer("poles", "Poles", 1, 4),
        num("breaking_capacity_ka", "Breaking capacity", "kA"),
        txt("spd_class", "SPD type / class"),
    ),
    "combiner_box": _ELECTRICAL + (integer("inputs", "Inputs", 1, 64),),
    "meter": _ELECTRICAL + (enum("meter_type", "Meter type", ("net", "generation", "other")),),
    "earthing": (txt("description", "Description"),),
    "accessory": (txt("description", "Description"),),
}


def fields_for(category_code: str) -> tuple[SpecField, ...]:
    return SPECS.get(category_code, ())


def validate_spec(category_code: str, data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Return (clean spec, errors). Null values are dropped: unknown stays unknown."""
    defs = {f.key: f for f in fields_for(category_code)}
    clean: dict[str, Any] = {}
    errors: list[str] = []
    for key, value in data.items():
        f = defs.get(key)
        if f is None:
            errors.append(f"{key}: not a field for this category")
            continue
        if value is None:
            continue
        if f.type in ("number", "integer"):
            ok = (
                isinstance(value, int | float)
                and not isinstance(value, bool)
                and math.isfinite(value)
            )
            if f.type == "integer":
                ok = ok and float(value).is_integer()
            if not ok:
                errors.append(
                    f"{key}: must be a {'whole number' if f.type == 'integer' else 'number'}"
                )
                continue
            if f.min is not None and value < f.min:
                errors.append(f"{key}: must be at least {f.min:g}")
                continue
            if f.max is not None and value > f.max:
                errors.append(f"{key}: must be at most {f.max:g}")
                continue
            clean[key] = int(value) if f.type == "integer" else value
        elif f.type == "boolean":
            if not isinstance(value, bool):
                errors.append(f"{key}: must be true or false")
                continue
            clean[key] = value
        elif f.type == "enum":
            if value not in f.choices:
                errors.append(f"{key}: must be one of {', '.join(f.choices)}")
                continue
            clean[key] = value
        else:
            if not isinstance(value, str) or len(value) > 500:
                errors.append(f"{key}: must be text up to 500 characters")
                continue
            if value.strip():
                clean[key] = value.strip()
    return clean, errors


def missing_required(category_code: str, spec: dict[str, Any]) -> list[str]:
    return [f.key for f in fields_for(category_code) if f.required and spec.get(f.key) is None]

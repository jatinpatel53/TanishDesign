"""Grid-tied string checks (ruleset TSDC-GT-STRING).

Formulas, with T in °C and coefficients in %/°C:
    Voc(T) = Voc_stc × (1 + β_Voc/100 × (T − 25))
    Vmp(T) = Vmp_stc × (1 + γ/100 × (T − 25)), γ = Vmp coefficient, or the Pmax coefficient when the
             datasheet gives no Vmp coefficient (stated as an assumption in the result)
    Isc(T) = Isc_stc × (1 + α_Isc/100 × (T − 25))
String voltage = modules in series × module voltage.
MPPT current = parallel strings × module current.

Rounding: all arithmetic is Decimal at 28 significant digits; comparisons use the unrounded values;
reported outputs are rounded half-up to 0.01 V or A.
"""

from __future__ import annotations

from dataclasses import asdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from engine import ENGINE_VERSION
from engine.model import (
    STATUS_ORDER,
    Finding,
    InverterData,
    ModuleData,
    Result,
    Status,
    StringCheckInput,
)
from engine.rulesets import RULESETS

STC = Decimal(25)
HUNDRED = Decimal(100)
CENT = Decimal("0.01")
# Plausible cell temperature range for inputs; outside it the input is refused as an error.
CELL_TEMP_RANGE = (Decimal(-60), Decimal(110))


def q(v: Decimal) -> str:
    """Report a value rounded half-up to 0.01."""
    return str(v.quantize(CENT, rounding=ROUND_HALF_UP))


def correct(stc: Decimal, coeff_pct: Decimal, temp_c: Decimal) -> Decimal:
    return stc * (1 + coeff_pct / HUNDRED * (temp_c - STC))


def _jsonable(o: Any) -> Any:
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, list | tuple):
        return [_jsonable(v) for v in o]
    return o


def normalize(inp: StringCheckInput) -> dict[str, Any]:
    out = _jsonable(asdict(inp))
    assert isinstance(out, dict)  # noqa: S101 - asdict always returns a dict
    return out


MODULE_FIELDS: dict[str, str] = {
    "voc_v": "Open-circuit voltage (Voc)",
    "vmp_v": "Voltage at Pmax (Vmp)",
    "isc_a": "Short-circuit current (Isc)",
    "imp_a": "Current at Pmax (Imp)",
    "max_system_voltage_v": "Max system voltage",
    "temp_coeff_voc_pct_per_c": "Temperature coefficient of Voc",
    "temp_coeff_isc_pct_per_c": "Temperature coefficient of Isc",
}
INVERTER_FIELDS: dict[str, str] = {
    "max_dc_voltage_v": "Max DC input voltage",
    "mppt_voltage_min_v": "MPPT voltage range (min)",
    "mppt_voltage_max_v": "MPPT voltage range (max)",
    "mppt_count": "Number of MPPTs",
    "max_input_current_per_mppt_a": "Max input current per MPPT",
    "max_short_circuit_current_per_mppt_a": "Max short-circuit current per MPPT",
}


def _missing(m: ModuleData, inv: InverterData) -> list[Finding]:
    out = []
    for key, label in MODULE_FIELDS.items():
        if getattr(m, key) is None:
            out.append(
                Finding(
                    "DATA-MODULE",
                    "incomplete",
                    f"Module datasheet value missing: {label}",
                    f"{m.name} has no approved value for {label}, so the checks that need it "
                    "cannot run.",
                    "Add it to a new datasheet version in the catalogue and get it approved.",
                    trace={"field": f"module.{key}"},
                )
            )
    if m.temp_coeff_vmp_pct_per_c is None and m.temp_coeff_pmax_pct_per_c is None:
        out.append(
            Finding(
                "DATA-MODULE",
                "incomplete",
                "Module datasheet value missing: temperature coefficient of Vmp or Pmax",
                "The MPPT window check needs the Vmp coefficient, or the Pmax coefficient in its "
                "place.",
                "Add the coefficient to the module's datasheet in the catalogue.",
                trace={"field": "module.temp_coeff_vmp_pct_per_c"},
            )
        )
    for key, label in INVERTER_FIELDS.items():
        if getattr(inv, key) is None:
            out.append(
                Finding(
                    "DATA-INVERTER",
                    "incomplete",
                    f"Inverter datasheet value missing: {label}",
                    f"{inv.name} has no approved value for {label}, so the checks that need it "
                    "cannot run.",
                    "Add it to a new datasheet version in the catalogue and get it approved.",
                    trace={"field": f"inverter.{key}"},
                )
            )
    return out


def _conditions(inp: StringCheckInput) -> list[Finding]:
    c = inp.conditions
    out = []
    for key, label in (
        ("min_cell_temp_c", "minimum cell temperature"),
        ("max_cell_temp_c", "maximum cell temperature"),
    ):
        v = getattr(c, key)
        if v is None:
            out.append(
                Finding(
                    "DATA-SITE",
                    "incomplete",
                    f"Site value missing: {label}",
                    f"The {label} for this site has not been entered. There is no default.",
                    "Enter it from the site's climate data.",
                    trace={"field": f"conditions.{key}"},
                )
            )
        elif not CELL_TEMP_RANGE[0] <= v <= CELL_TEMP_RANGE[1]:
            out.append(
                Finding(
                    "DATA-SITE",
                    "fail",
                    f"Implausible {label}: {v} °C",
                    f"Cell temperatures must lie between {CELL_TEMP_RANGE[0]} and "
                    f"{CELL_TEMP_RANGE[1]} °C.",
                    "Check the value entered.",
                    trace={"field": f"conditions.{key}", "value": str(v)},
                )
            )
    if (
        c.min_cell_temp_c is not None
        and c.max_cell_temp_c is not None
        and c.min_cell_temp_c >= c.max_cell_temp_c
    ):
        out.append(
            Finding(
                "DATA-SITE",
                "fail",
                "Minimum cell temperature is not below the maximum",
                f"Minimum {c.min_cell_temp_c} °C, maximum {c.max_cell_temp_c} °C.",
                "Check the values entered.",
            )
        )
    return out


def _layout(inp: StringCheckInput) -> list[Finding]:
    out = []
    inv = inp.inverter
    if inp.inverter_count < 1:
        out.append(Finding("CFG-COUNT", "fail", "Inverter count must be at least 1", ""))
    seen: set[int] = set()
    for m in inp.mppts:
        if m.modules_per_string < 1 or m.strings < 1:
            out.append(
                Finding(
                    "CFG-MPPT",
                    "fail",
                    f"MPPT {m.mppt}: modules per string and strings must be at least 1",
                    "",
                    mppt=m.mppt,
                )
            )
        if m.mppt in seen:
            out.append(
                Finding("CFG-MPPT", "fail", f"MPPT {m.mppt} is listed twice", "", mppt=m.mppt)
            )
        seen.add(m.mppt)
        if inv.mppt_count is not None and not 1 <= m.mppt <= inv.mppt_count:
            out.append(
                Finding(
                    "CFG-MPPT",
                    "fail",
                    f"MPPT {m.mppt} does not exist on this inverter",
                    f"{inv.name} has {inv.mppt_count} MPPT inputs.",
                    "Use MPPT numbers from 1 to the inverter's MPPT count.",
                    mppt=m.mppt,
                )
            )
    if not inp.mppts:
        out.append(
            Finding("CFG-MPPT", "fail", "No strings are connected", "Add at least one MPPT input.")
        )
    return out


def _status(findings: list[Finding]) -> Status:
    worst = "pass"
    for f in findings:
        sev = "pass" if f.severity == "info" else f.severity
        if STATUS_ORDER[sev] > STATUS_ORDER[worst]:
            worst = sev
    return worst  # type: ignore[return-value]


def check_strings(inp: StringCheckInput) -> Result:
    ruleset = RULESETS.get(inp.method)
    normalized = normalize(inp)
    if ruleset is None:
        return Result(
            status="unsupported",
            engine_version=ENGINE_VERSION,
            ruleset_id="none",
            ruleset_version="none",
            outputs={},
            findings=(
                Finding(
                    "METHOD",
                    "incomplete",
                    f"Method not supported: {inp.method}",
                    "Only these methods are supported: " + ", ".join(sorted(RULESETS)) + ".",
                ),
            ),
            assumptions=(),
            normalized_input=normalized,
        )

    m, inv, c = inp.module, inp.inverter, inp.conditions
    findings: list[Finding] = []
    findings += _missing(m, inv)
    findings += _conditions(inp)
    findings += _layout(inp)
    assumptions = [
        "Cell temperatures are the values entered for this site; the engine applies no defaults.",
        "Temperature corrections are linear from STC (25 °C cell temperature).",
        "Every string on one MPPT has the same number of the same module, facing the same way.",
    ]
    vmp_coeff = m.temp_coeff_vmp_pct_per_c
    if vmp_coeff is None and m.temp_coeff_pmax_pct_per_c is not None:
        vmp_coeff = m.temp_coeff_pmax_pct_per_c
        assumptions.append(
            "The datasheet gives no Vmp temperature coefficient, so the Pmax coefficient is used "
            "for Vmp."
        )
    if m.bifacial:
        findings.append(
            Finding(
                "MOD-BIFACIAL",
                "warning",
                "Bifacial rear-side gain is not included",
                "The module is bifacial. Rear-side gain raises string current above the front-side "
                "values used here.",
                "Check the MPPT current limits with the manufacturer's bifacial current values.",
            )
        )

    tmin, tmax = c.min_cell_temp_c, c.max_cell_temp_c
    temps_ok = not any(f.rule_id == "DATA-SITE" for f in findings)
    per_mppt: list[dict[str, Any]] = []

    # Per-module values at the temperature extremes.
    voc_cold = (
        correct(m.voc_v, m.temp_coeff_voc_pct_per_c, tmin)
        if temps_ok
        and tmin is not None
        and m.voc_v is not None
        and m.temp_coeff_voc_pct_per_c is not None
        else None
    )
    vmp_hot = vmp_cold = None
    if (
        temps_ok
        and tmin is not None
        and tmax is not None
        and m.vmp_v is not None
        and vmp_coeff is not None
    ):
        vmp_hot = correct(m.vmp_v, vmp_coeff, tmax)
        vmp_cold = correct(m.vmp_v, vmp_coeff, tmin)
    isc_hot = (
        correct(m.isc_a, m.temp_coeff_isc_pct_per_c, tmax)
        if temps_ok
        and tmax is not None
        and m.isc_a is not None
        and m.temp_coeff_isc_pct_per_c is not None
        else None
    )

    for mp in sorted(inp.mppts, key=lambda x: x.mppt):
        n, p = Decimal(mp.modules_per_string), Decimal(mp.strings)
        row: dict[str, Any] = {
            "mppt": mp.mppt,
            "modules_per_string": mp.modules_per_string,
            "strings": mp.strings,
        }
        if mp.modules_per_string < 1 or mp.strings < 1:
            per_mppt.append(row)
            continue
        # VOC-MAX: string Voc at the coldest cell temperature.
        if voc_cold is not None:
            v = n * voc_cold
            row["string_voc_cold_v"] = q(v)
            trace = {
                "formula": "N × Voc_stc × (1 + β_Voc/100 × (T_min − 25))",
                "N": mp.modules_per_string,
                "Voc_stc": str(m.voc_v),
                "beta_voc": str(m.temp_coeff_voc_pct_per_c),
                "T_min": str(tmin),
                "result_v": q(v),
            }
            if inv.max_dc_voltage_v is not None:
                ok = v <= inv.max_dc_voltage_v
                findings.append(
                    Finding(
                        "VOC-INV",
                        "info" if ok else "fail",
                        f"MPPT {mp.mppt}: cold string Voc {q(v)} V "
                        f"{'within' if ok else 'above'} inverter max {inv.max_dc_voltage_v} V",
                        "Highest string voltage, at the minimum cell temperature, compared with "
                        "the inverter's maximum DC input voltage.",
                        None if ok else "Use fewer modules per string.",
                        mppt=mp.mppt,
                        trace={**trace, "limit_v": str(inv.max_dc_voltage_v)},
                    )
                )
            if m.max_system_voltage_v is not None:
                ok = v <= m.max_system_voltage_v
                findings.append(
                    Finding(
                        "VOC-MOD",
                        "info" if ok else "fail",
                        f"MPPT {mp.mppt}: cold string Voc {q(v)} V "
                        f"{'within' if ok else 'above'} module max system voltage "
                        f"{m.max_system_voltage_v} V",
                        "Highest string voltage compared with the module's rated system voltage.",
                        None if ok else "Use fewer modules per string.",
                        mppt=mp.mppt,
                        trace={**trace, "limit_v": str(m.max_system_voltage_v)},
                    )
                )
        # MPPT window.
        if vmp_hot is not None and vmp_cold is not None:
            lo, hi = n * vmp_hot, n * vmp_cold
            row["string_vmp_hot_v"], row["string_vmp_cold_v"] = q(lo), q(hi)
            base = {
                "N": mp.modules_per_string,
                "Vmp_stc": str(m.vmp_v),
                "gamma": str(vmp_coeff),
                "T_min": str(tmin),
                "T_max": str(tmax),
            }
            if inv.mppt_voltage_min_v is not None:
                ok = lo >= inv.mppt_voltage_min_v
                findings.append(
                    Finding(
                        "MPPT-LOW",
                        "info" if ok else "warning",
                        f"MPPT {mp.mppt}: hot string Vmp {q(lo)} V "
                        f"{'within' if ok else 'below'} MPPT minimum {inv.mppt_voltage_min_v} V",
                        "Lowest operating voltage, at the maximum cell temperature. Below the MPPT "
                        "range the inverter loses energy or stops tracking.",
                        None if ok else "Use more modules per string.",
                        mppt=mp.mppt,
                        trace={
                            **base,
                            "formula": "N × Vmp_stc × (1 + γ/100 × (T_max − 25))",
                            "result_v": q(lo),
                            "limit_v": str(inv.mppt_voltage_min_v),
                        },
                    )
                )
            if inv.mppt_voltage_max_v is not None:
                ok = hi <= inv.mppt_voltage_max_v
                findings.append(
                    Finding(
                        "MPPT-HIGH",
                        "info" if ok else "warning",
                        f"MPPT {mp.mppt}: cold string Vmp {q(hi)} V "
                        f"{'within' if ok else 'above'} MPPT maximum {inv.mppt_voltage_max_v} V",
                        "Highest operating voltage, at the minimum cell temperature. Above the "
                        "MPPT range the inverter limits power.",
                        None if ok else "Use fewer modules per string.",
                        mppt=mp.mppt,
                        trace={
                            **base,
                            "formula": "N × Vmp_stc × (1 + γ/100 × (T_min − 25))",
                            "result_v": q(hi),
                            "limit_v": str(inv.mppt_voltage_max_v),
                        },
                    )
                )
        # Parallel strings.
        if inv.strings_per_mppt is not None:
            ok = mp.strings <= inv.strings_per_mppt
            findings.append(
                Finding(
                    "PAR-STRINGS",
                    "info" if ok else "fail",
                    f"MPPT {mp.mppt}: {mp.strings} string(s) "
                    f"{'within' if ok else 'above'} the limit of {inv.strings_per_mppt}",
                    "Parallel strings on one MPPT compared with the inverter's inputs.",
                    None if ok else "Spread the strings over more MPPTs or inverters.",
                    mppt=mp.mppt,
                    trace={"strings": mp.strings, "limit": inv.strings_per_mppt},
                )
            )
        else:
            findings.append(
                Finding(
                    "PAR-STRINGS",
                    "warning",
                    f"MPPT {mp.mppt}: parallel string limit not checked",
                    "The inverter datasheet gives no strings-per-MPPT limit.",
                    "Confirm the number of string inputs per MPPT from the inverter datasheet.",
                    mppt=mp.mppt,
                )
            )
        # Short-circuit current.
        if isc_hot is not None:
            i = p * isc_hot
            row["mppt_isc_hot_a"] = q(i)
            if inv.max_short_circuit_current_per_mppt_a is not None:
                ok = i <= inv.max_short_circuit_current_per_mppt_a
                findings.append(
                    Finding(
                        "ISC-MPPT",
                        "info" if ok else "fail",
                        f"MPPT {mp.mppt}: short-circuit current {q(i)} A "
                        f"{'within' if ok else 'above'} inverter max "
                        f"{inv.max_short_circuit_current_per_mppt_a} A",
                        "Parallel strings × module Isc at the maximum cell temperature, compared "
                        "with the inverter's maximum short-circuit current per MPPT.",
                        None if ok else "Use fewer parallel strings on this MPPT.",
                        mppt=mp.mppt,
                        trace={
                            "formula": "P × Isc_stc × (1 + α_Isc/100 × (T_max − 25))",
                            "P": mp.strings,
                            "Isc_stc": str(m.isc_a),
                            "alpha_isc": str(m.temp_coeff_isc_pct_per_c),
                            "T_max": str(tmax),
                            "result_a": q(i),
                            "limit_a": str(inv.max_short_circuit_current_per_mppt_a),
                        },
                    )
                )
        # Operating current.
        if m.imp_a is not None and inv.max_input_current_per_mppt_a is not None:
            i = p * m.imp_a
            row["mppt_imp_a"] = q(i)
            ok = i <= inv.max_input_current_per_mppt_a
            findings.append(
                Finding(
                    "IMP-MPPT",
                    "info" if ok else "warning",
                    f"MPPT {mp.mppt}: operating current {q(i)} A "
                    f"{'within' if ok else 'above'} inverter max input "
                    f"{inv.max_input_current_per_mppt_a} A",
                    "Parallel strings × module Imp at STC. Above the limit the inverter caps the "
                    "current and energy is lost.",
                    None if ok else "Use fewer parallel strings on this MPPT.",
                    mppt=mp.mppt,
                    trace={
                        "formula": "P × Imp_stc",
                        "P": mp.strings,
                        "Imp_stc": str(m.imp_a),
                        "result_a": q(i),
                        "limit_a": str(inv.max_input_current_per_mppt_a),
                    },
                )
            )
        per_mppt.append(row)

    modules = sum(x.modules_per_string * x.strings for x in inp.mppts) * max(inp.inverter_count, 0)
    outputs: dict[str, Any] = {"mppts": per_mppt, "modules_connected": modules}
    if m.pmax_w is not None:
        dc_kw = Decimal(modules) * m.pmax_w / 1000
        outputs["dc_capacity_kwp"] = str(dc_kw.quantize(Decimal("0.001"), ROUND_HALF_UP))
        if inv.rated_ac_power_kw:
            ratio = dc_kw / (inv.rated_ac_power_kw * inp.inverter_count or 1)
            outputs["dc_ac_ratio"] = str(ratio.quantize(CENT, ROUND_HALF_UP))
    if inp.layout_module_count is not None and inp.layout_module_count != modules:
        findings.append(
            Finding(
                "CFG-LAYOUT",
                "warning",
                f"Strings connect {modules} modules but the roof layout has "
                f"{inp.layout_module_count}",
                "Every module in the layout should be on exactly one string.",
                "Change the strings or the layout so the counts match.",
                trace={"strings": modules, "layout": inp.layout_module_count},
            )
        )
    if voc_cold is not None:
        outputs["module_voc_cold_v"] = q(voc_cold)
    if vmp_hot is not None and vmp_cold is not None:
        outputs["module_vmp_hot_v"], outputs["module_vmp_cold_v"] = q(vmp_hot), q(vmp_cold)
    if isc_hot is not None:
        outputs["module_isc_hot_a"] = q(isc_hot)

    return Result(
        status=_status(findings),
        engine_version=ENGINE_VERSION,
        ruleset_id=ruleset.id,
        ruleset_version=ruleset.version,
        outputs=outputs,
        findings=tuple(findings),
        assumptions=tuple(assumptions),
        normalized_input=normalized,
    )


def result_dict(r: Result) -> dict[str, Any]:
    out = _jsonable(asdict(r))
    assert isinstance(out, dict)  # noqa: S101
    return out

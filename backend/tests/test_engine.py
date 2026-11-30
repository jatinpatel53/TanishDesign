"""Engineering engine: golden vectors, boundaries, missing data, unsupported methods, monotonic
properties, and the rule that the engine imports nothing from the API or cloud libraries."""

import ast
import json
import random
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from engine.model import Conditions, InverterData, ModuleData, MpptInput, StringCheckInput
from engine.strings import check_strings, correct, result_dict

GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "engine_golden.json").read_text())


def _dec(v: Any) -> Any:
    return Decimal(v) if isinstance(v, str) else v


def module(**over: Any) -> ModuleData:
    d = {k: _dec(v) for k, v in GOLDEN["module"].items() if k != "name"}
    return ModuleData(
        name=GOLDEN["module"]["name"], product_id=None, spec_version_id=None, **{**d, **over}
    )


def inverter(**over: Any) -> InverterData:
    d = {k: _dec(v) for k, v in GOLDEN["inverter"].items() if k != "name"}
    return InverterData(
        name=GOLDEN["inverter"]["name"], product_id=None, spec_version_id=None, **{**d, **over}
    )


def make(
    mppts: list[tuple[int, int, int]],
    tmin: str | None = "-5",
    tmax: str | None = "70",
    mod: ModuleData | None = None,
    inv: InverterData | None = None,
    method: str = "manufacturer_limits",
    layout: int | None = None,
) -> StringCheckInput:
    return StringCheckInput(
        method=method,
        module=mod or module(),
        inverter=inv or inverter(),
        inverter_count=1,
        mppts=tuple(MpptInput(a, b, c) for a, b, c in mppts),
        conditions=Conditions(
            Decimal(tmin) if tmin is not None else None,
            Decimal(tmax) if tmax is not None else None,
        ),
        layout_module_count=layout,
    )


def rules(res: Any, severity: str) -> set[str]:
    return {f.rule_id for f in res.findings if f.severity == severity}


@pytest.mark.parametrize("case", GOLDEN["cases"], ids=[c["id"] for c in GOLDEN["cases"]])
def test_golden_vectors(case: dict[str, Any]) -> None:
    inv = inverter(**{k: _dec(v) for k, v in case.get("inverter", {}).items()})
    c = case["conditions"]
    inp = make(
        [(m["mppt"], m["modules_per_string"], m["strings"]) for m in case["mppts"]],
        c["min_cell_temp_c"],
        c["max_cell_temp_c"],
        inv=inv,
    )
    res = check_strings(inp)
    exp = case["expect"]
    assert res.status == exp["status"], [f.title for f in res.findings]
    for k in ("module_voc_cold_v", "module_vmp_hot_v", "module_vmp_cold_v", "module_isc_hot_a"):
        if k in exp:
            assert res.outputs[k] == exp[k]
    for k in ("dc_capacity_kwp", "dc_ac_ratio"):
        if k in exp:
            assert res.outputs[k] == exp[k]
    row = next(r for r in res.outputs["mppts"] if r["mppt"] == 1)
    for k, v in exp.get("mppt1", {}).items():
        assert row[k] == v, k
    if "fail_rules" in exp:
        assert rules(res, "fail") == set(exp["fail_rules"])
    if "warning_rules" in exp:
        assert set(exp["warning_rules"]) <= rules(res, "warning")


def test_golden_file_is_marked_unreviewed_until_signed() -> None:
    # Flipping this needs a named reviewer and date; the test keeps the two in step.
    if GOLDEN["review_state"] != "awaiting_review":
        assert GOLDEN["reviewer"] and GOLDEN["reviewed_on"]


def test_temperature_correction() -> None:
    assert correct(Decimal("49.6"), Decimal("-0.28"), Decimal(25)) == Decimal("49.6")
    assert correct(Decimal("49.6"), Decimal("-0.28"), Decimal(-5)) == Decimal("53.76640")
    assert correct(Decimal("13.9"), Decimal("0.048"), Decimal(70)) == Decimal("14.200240")


def test_boundaries_are_inclusive() -> None:
    v20 = 20 * correct(Decimal("49.6"), Decimal("-0.28"), Decimal(-5))
    at = check_strings(make([(1, 20, 1)], inv=inverter(max_dc_voltage_v=v20)))
    assert "VOC-INV" not in rules(at, "fail")
    over = check_strings(make([(1, 20, 1)], inv=inverter(max_dc_voltage_v=v20 - Decimal("0.0001"))))
    assert "VOC-INV" in rules(over, "fail") and over.status == "fail"
    isc2 = 2 * correct(Decimal("13.9"), Decimal("0.048"), Decimal(70))
    at = check_strings(make([(1, 10, 2)], inv=inverter(max_short_circuit_current_per_mppt_a=isc2)))
    assert "ISC-MPPT" not in rules(at, "fail")
    over = check_strings(
        make(
            [(1, 10, 2)],
            inv=inverter(max_short_circuit_current_per_mppt_a=isc2 - Decimal("0.001")),
        )
    )
    assert "ISC-MPPT" in rules(over, "fail")


def test_missing_data_is_incomplete_never_pass() -> None:
    res = check_strings(make([(1, 10, 1)], tmin=None))
    assert res.status == "incomplete" and "DATA-SITE" in rules(res, "incomplete")
    assert "module_voc_cold_v" not in res.outputs
    res = check_strings(make([(1, 10, 1)], mod=module(temp_coeff_voc_pct_per_c=None)))
    assert res.status == "incomplete" and not any(f.rule_id == "VOC-INV" for f in res.findings)
    res = check_strings(make([(1, 10, 1)], inv=inverter(max_short_circuit_current_per_mppt_a=None)))
    assert res.status == "incomplete"
    res = check_strings(
        make(
            [(1, 10, 1)], mod=module(temp_coeff_vmp_pct_per_c=None, temp_coeff_pmax_pct_per_c=None)
        )
    )
    assert res.status == "incomplete" and "module_vmp_hot_v" not in res.outputs
    # A fail still wins over missing data elsewhere.
    res = check_strings(make([(1, 30, 1)], inv=inverter(max_short_circuit_current_per_mppt_a=None)))
    assert res.status == "fail"


def test_vmp_coefficient_choice_is_explicit() -> None:
    res = check_strings(make([(1, 10, 1)]))
    assert any("Pmax coefficient is used" in a for a in res.assumptions)
    res = check_strings(make([(1, 10, 1)], mod=module(temp_coeff_vmp_pct_per_c=Decimal("-0.3"))))
    assert not any("Pmax coefficient" in a for a in res.assumptions)
    assert res.outputs["module_vmp_hot_v"] == "36.16"  # 41.8 × (1 − 0.003 × 45)


def test_unsupported_method_and_bad_inputs() -> None:
    res = check_strings(make([(1, 10, 1)], method="IS-16221-2024"))
    assert res.status == "unsupported" and res.ruleset_id == "none"
    res = check_strings(make([(3, 10, 1)]))
    assert res.status == "fail" and "CFG-MPPT" in rules(res, "fail")
    res = check_strings(make([(1, 10, 1), (1, 10, 1)]))
    assert "CFG-MPPT" in rules(res, "fail")
    res = check_strings(make([(1, 10, 1)], tmin="80", tmax="70"))
    assert res.status == "fail" and "DATA-SITE" in rules(res, "fail")
    res = check_strings(make([]))
    assert res.status == "fail"
    res = check_strings(make([(1, 10, 1)], inv=inverter(strings_per_mppt=None)))
    assert res.status == "warning" and "PAR-STRINGS" in rules(res, "warning")
    res = check_strings(make([(1, 10, 1)], mod=module(bifacial=True)))
    assert "MOD-BIFACIAL" in rules(res, "warning")
    res = check_strings(make([(1, 10, 1)], layout=12))
    assert "CFG-LAYOUT" in rules(res, "warning")


def test_result_is_reproducible_and_serializable() -> None:
    inp = make([(1, 10, 1), (2, 9, 2)])
    a, b = result_dict(check_strings(inp)), result_dict(check_strings(inp))
    assert a == b
    assert json.loads(json.dumps(a)) == a
    assert a["normalized_input"]["module"]["voc_v"] == "49.6"
    assert a["engine_version"] and a["ruleset_version"] == "1.0.0-draft"
    traced = [f for f in a["findings"] if f["rule_id"] == "VOC-INV"]
    assert traced and traced[0]["trace"]["formula"].startswith("N × Voc_stc")


def test_monotonic_properties() -> None:
    rng = random.Random(7)  # noqa: S311 - test data
    for _ in range(200):
        n = rng.randint(1, 30)
        tmin = Decimal(rng.randint(-40, 20))
        tmax = tmin + rng.randint(1, 60)
        beta = -Decimal(rng.randint(20, 40)) / 100
        mod = module(temp_coeff_voc_pct_per_c=beta)
        base = check_strings(make([(1, n, 1)], str(tmin), str(tmax), mod=mod))
        more = check_strings(make([(1, n + 1, 1)], str(tmin), str(tmax), mod=mod))
        colder = check_strings(make([(1, n, 1)], str(tmin - 5), str(tmax), mod=mod))
        v = Decimal(base.outputs["mppts"][0]["string_voc_cold_v"])
        assert Decimal(more.outputs["mppts"][0]["string_voc_cold_v"]) > v
        assert Decimal(colder.outputs["mppts"][0]["string_voc_cold_v"]) > v
        # A string that fails on voltage keeps failing with more modules.
        if "VOC-INV" in rules(base, "fail"):
            assert "VOC-INV" in rules(more, "fail")
        # Status never improves when a limit is tightened.
        tight = check_strings(
            make(
                [(1, n, 1)],
                str(tmin),
                str(tmax),
                mod=mod,
                inv=inverter(max_dc_voltage_v=v - 1),
            )
        )
        assert tight.status == "fail"


def test_engine_imports_nothing_from_the_api_or_cloud() -> None:
    banned = ("fastapi", "sqlalchemy", "google", "app", "pydantic", "starlette", "psycopg")
    root = Path(__file__).parent.parent / "engine"
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                assert name.split(".")[0] not in banned, f"{path.name} imports {name}"


def test_replace_keeps_inputs_frozen() -> None:
    inp = make([(1, 10, 1)])
    assert replace(inp, inverter_count=2).inverter_count == 2 and inp.inverter_count == 1

"""Plan-view geometry: shared vectors (the browser editor runs the same file) and properties of
auto-fill. No database needed."""

import json
import math
import random
from pathlib import Path
from typing import Any

import pytest

from app.design import geometry as g
from app.design.analysis import analyse
from app.design.schemas import DesignIn

FIXTURE = Path(__file__).parent / "fixtures" / "geometry_cases.json"
CASES = json.loads(FIXTURE.read_text())["cases"]


def _poly(v: list[list[float]]) -> tuple[tuple[float, float], ...]:
    return tuple((float(x), float(y)) for x, y in v)


def _rules(r: dict[str, Any]) -> g.RoofRules:
    return g.RoofRules(
        outline=_poly(r["outline"]),
        setback=r["setback"],
        obstacles=tuple(g.Obstacle(_poly(o["polygon"]), o["clearance"]) for o in r["obstacles"]),
    )


def _run(case: dict[str, Any]) -> object:
    fn, a = case["fn"], case["args"]
    if fn in ("is_simple", "area"):
        return getattr(g, fn)(_poly(a[0]))
    if fn == "point_in_polygon":
        return g.point_in_polygon((a[0][0], a[0][1]), _poly(a[1]))
    if fn in ("polygons_overlap", "polygon_inside", "boundary_distance"):
        return getattr(g, fn)(_poly(a[0]), _poly(a[1]))
    if fn == "module_issue":
        x, y, w, h, ang, roof = a
        return g.module_issue(g.module_footprint(x, y, w, h, ang), _rules(roof))
    if fn == "auto_fill_count":
        return len(g.auto_fill(_rules(a[0]), *a[1:]))
    raise AssertionError(fn)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_vectors(case: dict[str, Any]) -> None:
    got = _run(case)
    if "tol" in case:
        assert math.isclose(got, case["expect"], abs_tol=case["tol"])  # type: ignore[arg-type]
    else:
        assert got == case["expect"]


def _random_roof(rng: random.Random) -> g.RoofRules:
    """A star-shaped (so always simple) roof around the origin, with up to two obstacles."""
    n = rng.randint(4, 9)
    # Evenly spaced angles with jitter keep the origin inside, so the outline stays simple.
    angles = [(k + rng.uniform(-0.3, 0.3)) * 2 * math.pi / n for k in range(n)]
    outline = tuple(
        (round(r * math.cos(t), 3), round(r * math.sin(t), 3))
        for t, r in ((t, rng.uniform(6, 15)) for t in angles)
    )
    obstacles = []
    for _ in range(rng.randint(0, 2)):
        cx, cy, s = rng.uniform(-3, 3), rng.uniform(-3, 3), rng.uniform(0.3, 1.5)
        square = ((cx, cy), (cx + s, cy), (cx + s, cy + s), (cx, cy + s))
        obstacles.append(g.Obstacle(square, rng.uniform(0, 0.6)))
    return g.RoofRules(outline, round(rng.uniform(0, 1.2), 3), tuple(obstacles))


@pytest.mark.parametrize("seed", range(12))
def test_auto_fill_never_breaks_a_rule(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - reproducible test data, not security
    roof = _random_roof(rng)
    assert g.is_simple(roof.outline)
    w, h = (1.134, 2.278) if rng.random() < 0.5 else (2.278, 1.134)
    angle = rng.choice([0, 0, 15, -30, 90])
    placed = g.auto_fill(roof, w, h, 0.02, 0.02, angle)
    for x, y in placed:
        assert g.module_issue(g.module_footprint(x, y, w, h, angle), roof) is None
        assert (x, y) == (round(x, 3), round(y, 3))
    for i, a in enumerate(placed):
        for b in placed[i + 1 :]:
            assert not g.modules_overlap(a, b, w, h)
    assert placed == g.auto_fill(roof, w, h, 0.02, 0.02, angle)  # deterministic


def test_analysis_flags_and_counts() -> None:
    design = DesignIn.model_validate(
        {
            "module": {"length_m": 2.278, "width_m": 1.134, "power_w": 550},
            "roofs": [
                {
                    "id": "r1",
                    "name": "Main roof",
                    "outline": [[0, 0], [10, 0], [10, 6], [0, 6]],
                    "setback_m": 0.5,
                    "obstacles": [
                        {
                            "id": "o1",
                            "kind": "water_tank",
                            "outline": [[6, 2], [7, 2], [7, 3], [6, 3]],
                        }
                    ],
                    "modules": [[1, 1], [2.154, 1], [2.5, 1], [9.5, 1], [6.2, 1.5]],
                },
                {"id": "r2", "name": "Bow tie", "outline": [[0, 0], [4, 4], [4, 0], [0, 4]]},
            ],
        }
    )
    a = analyse(design)
    assert a.module_count == 5 and a.capacity_kwp == 2.75
    assert a.roofs[0].area_m2 == 60 and a.roofs[0].capacity_kwp == 2.75
    codes = sorted((i.code, i.module_index) for i in a.issues if i.module_index is not None)
    assert ("outside_roof", 3) in codes and ("on_obstacle", 4) in codes
    assert any(c == "modules_overlap" for c, _ in codes)
    assert any(i.code == "roof_outline_invalid" and i.roof_id == "r2" for i in a.issues)


def test_analysis_requires_setback_and_module() -> None:
    design = DesignIn.model_validate(
        {
            "roofs": [
                {"id": "r", "name": "R", "outline": [[0, 0], [5, 0], [5, 5]], "modules": [[1, 1]]}
            ]
        }
    )
    codes = {i.code for i in analyse(design).issues}
    assert codes == {"setback_missing", "module_missing"}
    assert analyse(design).capacity_kwp is None


def test_coordinates_round_to_millimetres_and_reject_junk() -> None:
    d = DesignIn.model_validate(
        {"roofs": [{"id": "r", "name": "R", "outline": [[0.00049, 0], [5.12345, 0], [5, 5]]}]}
    )
    assert d.roofs[0].outline[1] == (5.123, 0)
    for bad in (
        {"roofs": [{"id": "r", "name": "R", "outline": [[0, 0], [1, 1]]}]},
        {"roofs": [{"id": "r", "name": "R", "outline": [[0, 0], [1, "x"], [1, 1]]}]},
        {"roofs": [{"id": "r!", "name": "R", "outline": [[0, 0], [1, 0], [1, 1]]}]},
        {"module": {"length_m": 0, "width_m": 1}},
        {"surprise": 1},
    ):
        with pytest.raises(ValueError):
            DesignIn.model_validate(bad)

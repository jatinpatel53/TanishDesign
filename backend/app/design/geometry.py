"""Plan-view geometry for roof layouts. Pure Python: no FastAPI, SQLAlchemy or cloud imports.

Conventions (see docs/adr/ADR-0002-design-geometry.md):
- Units are metres in a local project frame: x to the right (east), y down the screen (south).
- Polygons are lists of (x, y) vertices, closed implicitly, simple (no self-intersections).
- A roof's modules sit in a layout frame rotated by `angle_deg` about the origin. A module is stored
  by the layout-frame position of its top-left corner; its footprint is a rectangle.
- Every check uses EPS so values typed to the millimetre behave predictably.

The browser editor has a TypeScript twin (frontend/src/lib/geometry.ts); both are run against
backend/tests/fixtures/geometry_cases.json so they cannot drift apart.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

Point = tuple[float, float]
Polygon = Sequence[Point]

EPS = 1e-6


# ------------------------------------------------------------------ basics
def signed_area(poly: Polygon) -> float:
    n = len(poly)
    s = 0.0
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2


def area(poly: Polygon) -> float:
    return abs(signed_area(poly))


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_segment(p: Point, a: Point, b: Point) -> bool:
    return (
        abs(_cross(a, b, p)) <= EPS * max(1.0, math.dist(a, b))
        and min(a[0], b[0]) - EPS <= p[0] <= max(a[0], b[0]) + EPS
        and min(a[1], b[1]) - EPS <= p[1] <= max(a[1], b[1]) + EPS
    )


def segments_cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    """True when the segments properly cross (touching at an end or overlapping collinearly is
    not a crossing)."""
    d1 = _cross(c, d, a)
    d2 = _cross(c, d, b)
    d3 = _cross(a, b, c)
    d4 = _cross(a, b, d)
    return ((d1 > EPS and d2 < -EPS) or (d1 < -EPS and d2 > EPS)) and (
        (d3 > EPS and d4 < -EPS) or (d3 < -EPS and d4 > EPS)
    )


def segments_touch(a: Point, b: Point, c: Point, d: Point) -> bool:
    return (
        segments_cross(a, b, c, d)
        or _on_segment(a, c, d)
        or _on_segment(b, c, d)
        or _on_segment(c, a, b)
        or _on_segment(d, a, b)
    )


def _edges(poly: Polygon) -> list[tuple[Point, Point]]:
    return [(poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly))]


def is_simple(poly: Polygon) -> bool:
    """At least 3 vertices, a real area and no edge crossing or touching a non-adjacent edge."""
    n = len(poly)
    if n < 3 or area(poly) <= EPS:
        return False
    for i in range(n):
        if math.dist(poly[i], poly[(i + 1) % n]) <= EPS:
            return False
    edges = _edges(poly)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            if segments_touch(*edges[i], *edges[j]):
                return False
    return True


def point_in_polygon(p: Point, poly: Polygon) -> int:
    """1 inside, 0 on the boundary, -1 outside."""
    for a, b in _edges(poly):
        if _on_segment(p, a, b):
            return 0
    x, y = p
    inside = False
    for (x1, y1), (x2, y2) in _edges(poly):
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xi:
                inside = not inside
    return 1 if inside else -1


def point_segment_distance(p: Point, a: Point, b: Point) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return math.dist(p, (ax + t * dx, ay + t * dy))


def segment_distance(a: Point, b: Point, c: Point, d: Point) -> float:
    if segments_touch(a, b, c, d):
        return 0.0
    return min(
        point_segment_distance(a, c, d),
        point_segment_distance(b, c, d),
        point_segment_distance(c, a, b),
        point_segment_distance(d, a, b),
    )


def boundary_distance(inner: Polygon, outer: Polygon) -> float:
    """Smallest distance between the two polygon boundaries."""
    return min(segment_distance(*e, *f) for e in _edges(inner) for f in _edges(outer))


def polygon_inside(inner: Polygon, outer: Polygon) -> bool:
    """Inner lies within outer (boundary contact allowed)."""
    if any(point_in_polygon(p, outer) < 0 for p in inner):
        return False
    if any(point_in_polygon(p, inner) > 0 for p in outer):
        return False
    return not any(segments_cross(*e, *f) for e in _edges(inner) for f in _edges(outer))


def polygons_overlap(a: Polygon, b: Polygon) -> bool:
    """Interiors overlap (edge or corner contact alone does not count)."""
    if any(segments_cross(*e, *f) for e in _edges(a) for f in _edges(b)):
        return True
    if any(point_in_polygon(p, b) > 0 for p in a) or any(point_in_polygon(p, a) > 0 for p in b):
        return True
    # Identical or collinear-edged shapes: test the centroids of each.
    return point_in_polygon(_centroid(a), b) > 0 or point_in_polygon(_centroid(b), a) > 0


def polygon_distance(a: Polygon, b: Polygon) -> float:
    if polygons_overlap(a, b):
        return 0.0
    return boundary_distance(a, b)


def _centroid(poly: Polygon) -> Point:
    return (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))


# ------------------------------------------------------------------ layout frame
def rotate(p: Point, angle_deg: float) -> Point:
    if angle_deg == 0:
        return p
    t = math.radians(angle_deg)
    c, s = math.cos(t), math.sin(t)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)


def module_footprint(x: float, y: float, w: float, h: float, angle_deg: float) -> list[Point]:
    """Corners of a module whose top-left is (x, y) in the layout frame, in project coordinates."""
    return [rotate(p, angle_deg) for p in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]


@dataclass(frozen=True)
class Obstacle:
    polygon: Polygon
    clearance: float


@dataclass(frozen=True)
class RoofRules:
    outline: Polygon
    setback: float
    obstacles: tuple[Obstacle, ...]


def module_issue(footprint: Polygon, roof: RoofRules) -> str | None:
    """Why this module footprint is not allowed on the roof, or None when it is."""
    if not polygon_inside(footprint, roof.outline):
        return "outside_roof"
    if boundary_distance(footprint, roof.outline) < roof.setback - EPS:
        return "in_setback"
    for ob in roof.obstacles:
        if polygons_overlap(footprint, ob.polygon) or polygon_inside(ob.polygon, footprint):
            return "on_obstacle"
        if boundary_distance(footprint, ob.polygon) < ob.clearance - EPS:
            return "near_obstacle"
    return None


def modules_overlap(a: Point, b: Point, w: float, h: float) -> bool:
    """Both modules are in the same layout frame and size, so an axis-aligned test is exact."""
    return abs(a[0] - b[0]) < w - EPS and abs(a[1] - b[1]) < h - EPS


def auto_fill(
    roof: RoofRules,
    w: float,
    h: float,
    gap_x: float,
    gap_y: float,
    angle_deg: float,
    max_modules: int = 5000,
) -> list[Point]:
    """Fill the roof with a regular grid of modules in the layout frame.

    Tries a few grid offsets and keeps the one that fits the most modules; ties go to the
    first offset tried, so the result is deterministic.
    """
    frame = [rotate(p, -angle_deg) for p in roof.outline]
    min_x = min(p[0] for p in frame) + roof.setback
    min_y = min(p[1] for p in frame) + roof.setback
    max_x = max(p[0] for p in frame)
    max_y = max(p[1] for p in frame)
    step_x, step_y = w + gap_x, h + gap_y
    if step_x <= EPS or step_y <= EPS:
        return []
    best: list[Point] = []
    shifts = (0.0, 0.25, 0.5, 0.75)
    for sx in shifts:
        for sy in shifts:
            placed: list[Point] = []
            y = min_y + sy * step_y
            while y + h <= max_y + EPS and len(placed) < max_modules:
                x = min_x + sx * step_x
                while x + w <= max_x + EPS and len(placed) < max_modules:
                    # Positions are stored to the millimetre, so check the rounded position.
                    pos = (round(x, 3), round(y, 3))
                    fp = module_footprint(pos[0], pos[1], w, h, angle_deg)
                    if module_issue(fp, roof) is None:
                        placed.append(pos)
                    x += step_x
                y += step_y
            if len(placed) > len(best):
                best = placed
    return best

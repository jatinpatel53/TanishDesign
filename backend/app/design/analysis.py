"""Check a design against the layout rules and summarise it. Pure: no web or database imports."""

from app.design import geometry as g
from app.design.schemas import Analysis, DesignIn, Issue, RoofIn, RoofSummary

MAX_LISTED_ISSUES = 200

MESSAGES = {
    "roof_outline_invalid": "The roof outline crosses itself or has no area",
    "obstacle_outline_invalid": "The obstacle outline crosses itself or has no area",
    "obstacle_outside_roof": "The obstacle is not on the roof",
    "setback_missing": "Set the fire-access setback before placing modules",
    "module_missing": "Choose a module before placing modules",
    "outside_roof": "Module is outside the roof",
    "in_setback": "Module is inside the setback",
    "on_obstacle": "Module sits on an obstacle",
    "near_obstacle": "Module is closer to an obstacle than its clearance",
    "modules_overlap": "Module overlaps another module",
}


def module_size(design: DesignIn, roof: RoofIn) -> tuple[float, float] | None:
    """Width and height of a module in the layout frame, by orientation."""
    if design.module is None:
        return None
    long, short = design.module.length_m, design.module.width_m
    return (short, long) if roof.layout.orientation == "portrait" else (long, short)


def rules_for(roof: RoofIn) -> g.RoofRules:
    return g.RoofRules(
        outline=roof.outline,
        setback=roof.setback_m or 0.0,
        obstacles=tuple(g.Obstacle(o.outline, o.clearance_m) for o in roof.obstacles),
    )


def analyse(design: DesignIn) -> Analysis:
    issues: list[Issue] = []
    count = 0

    def add(code: str, roof: RoofIn, **kw: object) -> None:
        nonlocal count
        count += 1
        if len(issues) < MAX_LISTED_ISSUES:
            issues.append(Issue(code=code, message=MESSAGES[code], roof_id=roof.id, **kw))

    power = design.module.power_w if design.module else None
    summaries: list[RoofSummary] = []
    total_modules = 0
    roof_area = 0.0
    for roof in design.roofs:
        n = len(roof.modules)
        total_modules += n
        a = g.area(roof.outline)
        roof_area += a
        summaries.append(
            RoofSummary(
                id=roof.id,
                name=roof.name,
                area_m2=round(a, 2),
                module_count=n,
                capacity_kwp=round(n * power / 1000, 3) if power else None,
            )
        )
        outline_ok = g.is_simple(roof.outline)
        if not outline_ok:
            add("roof_outline_invalid", roof)
        for ob in roof.obstacles:
            if not g.is_simple(ob.outline):
                add("obstacle_outline_invalid", roof, obstacle_id=ob.id)
            elif outline_ok and not g.polygons_overlap(ob.outline, roof.outline):
                add("obstacle_outside_roof", roof, obstacle_id=ob.id)
        if n == 0:
            continue
        if roof.setback_m is None:
            add("setback_missing", roof)
        size = module_size(design, roof)
        if size is None:
            add("module_missing", roof)
            continue
        if not outline_ok:
            continue
        w, h = size
        rules = rules_for(roof)
        angle = roof.layout.angle_deg
        for i, (x, y) in enumerate(roof.modules):
            why = g.module_issue(g.module_footprint(x, y, w, h, angle), rules)
            if why:
                add(why, roof, module_index=i)
        # Sort by position so the overlap check only compares near neighbours.
        order = sorted(range(n), key=lambda i: (roof.modules[i][1], roof.modules[i][0]))
        for k, i in enumerate(order):
            for j in order[k + 1 :]:
                if roof.modules[j][1] - roof.modules[i][1] >= h - g.EPS:
                    break
                if g.modules_overlap(roof.modules[i], roof.modules[j], w, h):
                    add("modules_overlap", roof, module_index=max(i, j))

    module_area = 0.0
    if design.module:
        module_area = total_modules * design.module.length_m * design.module.width_m
    return Analysis(
        module_count=total_modules,
        capacity_kwp=round(total_modules * power / 1000, 3) if power else None,
        roof_area_m2=round(roof_area, 2),
        module_area_m2=round(module_area, 2),
        roofs=summaries,
        issues=issues,
        issue_count=count,
    )

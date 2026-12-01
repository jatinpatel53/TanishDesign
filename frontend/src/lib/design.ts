// The roof layout document (mirrors backend/app/design/schemas.py) and its live checks.
import type { Basemap } from "@/lib/basemap";
import { area, autoFill, isSimple, moduleFootprint, moduleIssue, modulesOverlap, polygonsOverlap, type Point, type RoofRules } from "@/lib/geometry";

export type ObstacleKind = "vent" | "water_tank" | "skylight" | "staircase" | "parapet" | "shade" | "other";

export type ModuleSpec = { product_id: string | null; spec_version_id?: string | null; name: string | null; length_m: number; width_m: number; power_w: number | null };
export type Layout = { orientation: "portrait" | "landscape"; angle_deg: number; gap_x_m: number; gap_y_m: number };
export type ObstacleDoc = { id: string; name: string | null; kind: ObstacleKind; outline: Point[]; clearance_m: number };
export type RoofDoc = {
  id: string;
  name: string;
  outline: Point[];
  tilt_deg: number | null;
  azimuth_deg: number | null;
  setback_m: number | null;
  obstacles: ObstacleDoc[];
  layout: Layout;
  modules: Point[];
};
/** basemap: imagery traced under the plan (satellite pin or uploaded photo); absent in older designs. */
export type DesignDoc = { schema_version: 1; units: "m"; module: ModuleSpec | null; roofs: RoofDoc[]; basemap?: Basemap | null };

export type Issue = { code: string; message: string; roof_id: string | null; obstacle_id: string | null; module_index: number | null };
export type RoofSummary = { id: string; name: string; area_m2: number; module_count: number; capacity_kwp: number | null };
export type Analysis = {
  module_count: number;
  capacity_kwp: number | null;
  roof_area_m2: number;
  module_area_m2: number;
  roofs: RoofSummary[];
  issues: Issue[];
  issue_count: number;
};
export type DesignResponse = { project_id: string; revision_number: number; lock_version: number; editable: boolean; design: DesignDoc; analysis: Analysis };

export const OBSTACLE_LABEL: Record<ObstacleKind, string> = {
  vent: "Vent or pipe",
  water_tank: "Water tank",
  skylight: "Skylight",
  staircase: "Staircase room",
  parapet: "Parapet",
  shade: "Shade area",
  other: "Other",
};

export const ISSUE_TEXT: Record<string, string> = {
  roof_outline_invalid: "The roof outline crosses itself or has no area",
  obstacle_outline_invalid: "The obstacle outline crosses itself or has no area",
  obstacle_outside_roof: "The obstacle is not on the roof",
  setback_missing: "Set the fire-access setback before placing modules",
  module_missing: "Choose a module before placing modules",
  outside_roof: "Module is outside the roof",
  in_setback: "Module is inside the setback",
  on_obstacle: "Module sits on an obstacle",
  near_obstacle: "Module is closer to an obstacle than its clearance",
  modules_overlap: "Module overlaps another module",
};

/** Common module sizes as a starting point; the catalogue picker replaces these. */
export const MODULE_PRESETS: ModuleSpec[] = [
  { product_id: null, name: "Generic 540–550 W (2278 × 1134 mm)", length_m: 2.278, width_m: 1.134, power_w: 550 },
  { product_id: null, name: "Generic 580–600 W (2382 × 1134 mm)", length_m: 2.382, width_m: 1.134, power_w: 590 },
  { product_id: null, name: "Generic 440–450 W (1903 × 1134 mm)", length_m: 1.903, width_m: 1.134, power_w: 445 },
  { product_id: null, name: "Generic 400 W (1722 × 1134 mm)", length_m: 1.722, width_m: 1.134, power_w: 400 },
];

export const emptyDesign = (): DesignDoc => ({ schema_version: 1, units: "m", module: null, roofs: [] });

export function newId(prefix: string): string {
  return prefix + Math.random().toString(36).slice(2, 9);
}

export function rectOutline(x: number, y: number, w: number, h: number): Point[] {
  return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]].map(([a, b]) => [mm(a), mm(b)]) as Point[];
}

export const mm = (v: number) => Math.round(v * 1000) / 1000;

export function moduleSize(design: DesignDoc, roof: RoofDoc): [number, number] | null {
  if (!design.module) return null;
  const { length_m: l, width_m: w } = design.module;
  return roof.layout.orientation === "portrait" ? [w, l] : [l, w];
}

export function rulesFor(roof: RoofDoc): RoofRules {
  return { outline: roof.outline, setback: roof.setback_m ?? 0, obstacles: roof.obstacles.map((o) => ({ polygon: o.outline, clearance: o.clearance_m })) };
}

export function fillRoof(design: DesignDoc, roof: RoofDoc): Point[] {
  const size = moduleSize(design, roof);
  if (!size || roof.setback_m === null || !isSimple(roof.outline)) return [];
  return autoFill(rulesFor(roof), size[0], size[1], roof.layout.gap_x_m, roof.layout.gap_y_m, roof.layout.angle_deg);
}

/** The same checks as backend/app/design/analysis.py, run live in the browser. */
export function analyse(design: DesignDoc): { analysis: Analysis; badModules: Map<string, Set<number>> } {
  const issues: Issue[] = [];
  const badModules = new Map<string, Set<number>>();
  const add = (code: string, roofId: string, extra: Partial<Issue> = {}) =>
    issues.push({ code, message: ISSUE_TEXT[code] ?? code, roof_id: roofId, obstacle_id: null, module_index: null, ...extra });
  const power = design.module?.power_w ?? null;
  const roofs: RoofSummary[] = [];
  let total = 0;
  let roofArea = 0;
  for (const roof of design.roofs) {
    const bad = new Set<number>();
    badModules.set(roof.id, bad);
    const n = roof.modules.length;
    total += n;
    const a = area(roof.outline);
    roofArea += a;
    roofs.push({ id: roof.id, name: roof.name, area_m2: Math.round(a * 100) / 100, module_count: n, capacity_kwp: power ? Math.round(n * power) / 1000 : null });
    const outlineOk = isSimple(roof.outline);
    if (!outlineOk) add("roof_outline_invalid", roof.id);
    for (const ob of roof.obstacles) {
      if (!isSimple(ob.outline)) add("obstacle_outline_invalid", roof.id, { obstacle_id: ob.id });
      else if (outlineOk && !polygonsOverlap(ob.outline, roof.outline)) add("obstacle_outside_roof", roof.id, { obstacle_id: ob.id });
    }
    if (n === 0) continue;
    if (roof.setback_m === null) add("setback_missing", roof.id);
    const size = moduleSize(design, roof);
    if (!size) {
      add("module_missing", roof.id);
      continue;
    }
    if (!outlineOk) {
      roof.modules.forEach((_, i) => bad.add(i));
      continue;
    }
    const [w, h] = size;
    const rules = rulesFor(roof);
    roof.modules.forEach(([x, y], i) => {
      const why = moduleIssue(moduleFootprint(x, y, w, h, roof.layout.angle_deg), rules);
      if (why) {
        add(why, roof.id, { module_index: i });
        bad.add(i);
      }
    });
    const order = roof.modules.map((_, i) => i).sort((i, j) => roof.modules[i][1] - roof.modules[j][1] || roof.modules[i][0] - roof.modules[j][0]);
    for (let k = 0; k < order.length; k++) {
      const i = order[k];
      for (let m = k + 1; m < order.length; m++) {
        const j = order[m];
        if (roof.modules[j][1] - roof.modules[i][1] >= h - 1e-6) break;
        if (modulesOverlap(roof.modules[i], roof.modules[j], w, h)) {
          add("modules_overlap", roof.id, { module_index: Math.max(i, j) });
          bad.add(i);
          bad.add(j);
        }
      }
    }
  }
  const moduleArea = design.module ? total * design.module.length_m * design.module.width_m : 0;
  return {
    analysis: {
      module_count: total,
      capacity_kwp: power ? Math.round(total * power) / 1000 : null,
      roof_area_m2: Math.round(roofArea * 100) / 100,
      module_area_m2: Math.round(moduleArea * 100) / 100,
      roofs,
      issues: issues.slice(0, 200),
      issue_count: issues.length,
    },
    badModules,
  };
}

export function fmtM(v: number): string {
  return `${v.toLocaleString("en-IN", { maximumFractionDigits: 2 })} m`;
}

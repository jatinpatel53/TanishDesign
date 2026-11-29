// Runs the shared geometry vectors against the browser twin: `npm run test:geometry`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import * as g from "../src/lib/geometry.ts";

type Case = { name: string; fn: string; args: unknown[]; expect: unknown; tol?: number };
type RoofJson = { outline: g.Polygon; setback: number; obstacles: { polygon: g.Polygon; clearance: number }[] };

const { cases } = JSON.parse(readFileSync(new URL("../../backend/tests/fixtures/geometry_cases.json", import.meta.url), "utf8")) as { cases: Case[] };

const rules = (r: RoofJson): g.RoofRules => ({ outline: r.outline, setback: r.setback, obstacles: r.obstacles });

function run(c: Case): unknown {
  const a = c.args as never[];
  switch (c.fn) {
    case "is_simple": return g.isSimple(a[0]);
    case "area": return g.area(a[0]);
    case "point_in_polygon": return g.pointInPolygon(a[0], a[1]);
    case "polygons_overlap": return g.polygonsOverlap(a[0], a[1]);
    case "polygon_inside": return g.polygonInside(a[0], a[1]);
    case "boundary_distance": return g.boundaryDistance(a[0], a[1]);
    case "module_issue": {
      const [x, y, w, h, ang, roof] = a as unknown as [number, number, number, number, number, RoofJson];
      return g.moduleIssue(g.moduleFootprint(x, y, w, h, ang), rules(roof));
    }
    case "auto_fill_count": {
      const [roof, w, h, gx, gy, ang] = a as unknown as [RoofJson, number, number, number, number, number];
      return g.autoFill(rules(roof), w, h, gx, gy, ang).length;
    }
  }
  throw new Error(c.fn);
}

for (const c of cases) {
  test(c.name, () => {
    const got = run(c);
    if (c.tol !== undefined) assert.ok(Math.abs((got as number) - (c.expect as number)) <= c.tol, `${got} vs ${c.expect}`);
    else assert.equal(got, c.expect);
  });
}

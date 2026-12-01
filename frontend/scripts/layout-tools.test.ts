// Alignment, measuring and satellite-scale helpers: `npm run test:layout`.
import assert from "node:assert/strict";
import { test } from "node:test";

import * as b from "../src/lib/basemap.ts";
import type { Point } from "../src/lib/geometry.ts";
import * as t from "../src/lib/layout-tools.ts";

const near = (a: number, e: number, tol = 1e-6) => assert.ok(Math.abs(a - e) <= tol, `${a} != ${e}`);

test("closest gap between a module and the roof edge", () => {
  const roof: Point[] = [[0, 0], [10, 0], [10, 6], [0, 6]];
  const mod: Point[] = [[0.4, 1], [1.5, 1], [1.5, 3], [0.4, 3]];
  const g = t.closestBetween(mod, roof);
  near(g.d, 0.4);
  near(g.to[0], 0);
});

test("gap is zero where shapes touch", () => {
  near(t.closestBetween([[0, 0], [1, 0], [1, 1], [0, 1]], [[1, 0], [2, 0], [2, 1], [1, 1]]).d, 0);
});

test("align, distribute and close gaps", () => {
  const mods: Point[] = [[0, 0], [1.3, 0.2], [5, -0.1], [9, 9]];
  assert.deepEqual(t.alignModules(mods, [0, 1, 2], "top").slice(0, 3).map((m) => m[1]), [-0.1, -0.1, -0.1]);
  assert.deepEqual(t.alignModules(mods, [0, 1, 2], "bottom")[3], [9, 9]);
  assert.deepEqual(t.distributeModules(mods, [0, 1, 2], "x").map((m) => m[0]), [0, 2.5, 5, 9]);
  assert.deepEqual(t.packModules(mods, [2, 0, 1], "x", 1.154).map((m) => m[0]), [0, 1.154, 2.308, 9]);
});

test("a dragged module snaps edge to edge with the gap", () => {
  // Neighbour at x=0, module 1.134 wide, gap 0.02: the next slot starts at 1.154.
  const r = t.snapModuleMove([[1.17, 0]], [[0, 0]], 0, 0.01, 1.134, 2.278, 0.02, 0.02, 0.05);
  near(r.dx, -0.016);
  near(r.dy, 0); // lined up with the neighbour's row
  assert.ok(r.snappedX && r.snappedY);
  const far = t.snapModuleMove([[5, 0]], [[0, 0]], 0, 0, 1.134, 2.278, 0.02, 0.02, 0.05);
  assert.equal(far.snappedX, false);
});

test("row angle from an edge stays within -90..90", () => {
  near(t.edgeAngle([0, 0], [10, 0]), 0);
  near(t.edgeAngle([10, 0], [0, 0]), 0);
  near(t.edgeAngle([0, 0], [1, 1]), 45);
  near(t.edgeAngle([1, 1], [0, 0]), 45);
  near(t.edgeAngle([0, 0], [0, 5]), 90);
});

test("turning rows keeps the block where it was", () => {
  const mods: Point[] = [[2, 2], [3.2, 2]];
  const turned = t.turnModules(mods, 0, 30, 1, 2);
  const centre = (ms: Point[], deg: number) => {
    const c: Point = [ms.reduce((s, m) => s + m[0], 0) / ms.length + 0.5, ms.reduce((s, m) => s + m[1], 0) / ms.length + 1];
    const r = (deg * Math.PI) / 180;
    return [c[0] * Math.cos(r) - c[1] * Math.sin(r), c[0] * Math.sin(r) + c[1] * Math.cos(r)];
  };
  const before = centre(mods, 0), after = centre(turned, 30);
  near(after[0], before[0], 2e-3);
  near(after[1], before[1], 2e-3);
});

test("satellite scale: metres per pixel and plan round trip", () => {
  // Zoom 20 at 19.076 N: about 0.1412 m per pixel east-west, 0.1404 north-south.
  const [mx, my] = b.metresPerPixelXY(19.076, 20);
  near(mx, 0.14117, 1e-4);
  near(my, 0.14038, 1e-4);
  const pin = b.newSatellite(19.076, 72.8777, [10, 20]);
  const p = b.lonLatToPlan(pin, 72.8777, 19.076);
  near(p[0], 10);
  near(p[1], 20);
  // On the WGS84 ellipsoid at 19.076 N, 0.001 deg of longitude is 105.24 m and of latitude
  // 110.69 m (spherical Web Mercator would say 111.32 m).
  const east = b.lonLatToPlan(pin, 72.8787, 19.076);
  near(east[0] - 10, 105.244, 0.01);
  const north = b.lonLatToPlan(pin, 72.8777, 19.077);
  near(north[1] - 20, -110.69, 0.02);
  const back = b.planToLonLat(pin, [40, -5]);
  const again = b.lonLatToPlan(pin, back[0], back[1]);
  near(again[0], 40, 1e-6);
  near(again[1], -5, 1e-6);
});

test("visible tiles are bounded and placed at the pin", () => {
  const cfg: b.ImageryConfig = { provider: "esri", key: null };
  const pin = b.newSatellite(19.076, 72.8777, [0, 0]);
  const tiles = b.visibleTiles(cfg, pin, { x: -20, y: -15, w: 40, h: 30 }, 20, null);
  assert.ok(tiles.length > 0 && tiles.length < 30);
  for (const tl of tiles) assert.match(tl.url, /World_Imagery\/MapServer\/tile\/\d+\/\d+\/\d+$/);
  // Far outside the 600 m radius: nothing is fetched.
  assert.equal(b.visibleTiles(cfg, pin, { x: 5000, y: 5000, w: 40, h: 30 }, 20, null).length, 0);
  // Google needs a session first.
  assert.equal(b.visibleTiles({ provider: "google", key: "k" }, pin, { x: -20, y: -15, w: 40, h: 30 }, 20, null).length, 0);
  const g = b.visibleTiles({ provider: "google", key: "k" }, pin, { x: -20, y: -15, w: 40, h: 30 }, 20, "s1");
  assert.match(g[0].url, /^https:\/\/tile\.googleapis\.com\/v1\/2dtiles\/\d+\/\d+\/\d+\?session=s1&key=k$/);
});

test("latitude and longitude from typed text or a maps link", () => {
  assert.deepEqual(b.parseLatLon("19.0760, 72.8777"), [19.076, 72.8777]);
  assert.deepEqual(b.parseLatLon("19.076 N 72.8777 E"), [19.076, 72.8777]);
  assert.deepEqual(b.parseLatLon("https://www.google.com/maps/@19.0760,72.8777,19z"), [19.076, 72.8777]);
  assert.deepEqual(b.parseLatLon("https://maps.google.com/?q=19.076,72.8777"), [19.076, 72.8777]);
  assert.equal(b.parseLatLon("Mumbai"), null);
  assert.equal(b.parseLatLon("95, 72"), null);
});

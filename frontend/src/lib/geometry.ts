// Plan-view geometry for the design studio. A line-by-line twin of backend/app/design/geometry.py:
// both run backend/tests/fixtures/geometry_cases.json (see scripts/geometry.test.ts), so the
// editor's live checks always agree with the server. No imports, so Node can test it directly.

export type Point = [number, number];
export type Polygon = Point[];
export type Obstacle = { polygon: Polygon; clearance: number };
export type RoofRules = { outline: Polygon; setback: number; obstacles: Obstacle[] };
export type ModuleIssue = "outside_roof" | "in_setback" | "on_obstacle" | "near_obstacle";

export const EPS = 1e-6;

const dist = (a: Point, b: Point) => Math.hypot(a[0] - b[0], a[1] - b[1]);

export function signedArea(poly: Polygon): number {
  let s = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x1, y1] = poly[i];
    const [x2, y2] = poly[(i + 1) % poly.length];
    s += x1 * y2 - x2 * y1;
  }
  return s / 2;
}

export const area = (poly: Polygon) => Math.abs(signedArea(poly));

const cross = (o: Point, a: Point, b: Point) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);

function onSegment(p: Point, a: Point, b: Point): boolean {
  return (
    Math.abs(cross(a, b, p)) <= EPS * Math.max(1, dist(a, b)) &&
    Math.min(a[0], b[0]) - EPS <= p[0] && p[0] <= Math.max(a[0], b[0]) + EPS &&
    Math.min(a[1], b[1]) - EPS <= p[1] && p[1] <= Math.max(a[1], b[1]) + EPS
  );
}

export function segmentsCross(a: Point, b: Point, c: Point, d: Point): boolean {
  const d1 = cross(c, d, a), d2 = cross(c, d, b), d3 = cross(a, b, c), d4 = cross(a, b, d);
  return ((d1 > EPS && d2 < -EPS) || (d1 < -EPS && d2 > EPS)) && ((d3 > EPS && d4 < -EPS) || (d3 < -EPS && d4 > EPS));
}

export function segmentsTouch(a: Point, b: Point, c: Point, d: Point): boolean {
  return segmentsCross(a, b, c, d) || onSegment(a, c, d) || onSegment(b, c, d) || onSegment(c, a, b) || onSegment(d, a, b);
}

const edges = (poly: Polygon): [Point, Point][] => poly.map((p, i) => [p, poly[(i + 1) % poly.length]]);

export function isSimple(poly: Polygon): boolean {
  const n = poly.length;
  if (n < 3 || area(poly) <= EPS) return false;
  for (let i = 0; i < n; i++) if (dist(poly[i], poly[(i + 1) % n]) <= EPS) return false;
  const e = edges(poly);
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (j === i + 1 || (i === 0 && j === n - 1)) continue;
      if (segmentsTouch(e[i][0], e[i][1], e[j][0], e[j][1])) return false;
    }
  }
  return true;
}

/** 1 inside, 0 on the boundary, -1 outside. */
export function pointInPolygon(p: Point, poly: Polygon): number {
  for (const [a, b] of edges(poly)) if (onSegment(p, a, b)) return 0;
  const [x, y] = p;
  let inside = false;
  for (const [[x1, y1], [x2, y2]] of edges(poly)) {
    if (y1 > y !== y2 > y) {
      const xi = x1 + ((y - y1) * (x2 - x1)) / (y2 - y1);
      if (x < xi) inside = !inside;
    }
  }
  return inside ? 1 : -1;
}

export function pointSegmentDistance(p: Point, a: Point, b: Point): number {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const len2 = dx * dx + dy * dy;
  if (len2 === 0) return dist(p, a);
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2));
  return dist(p, [a[0] + t * dx, a[1] + t * dy]);
}

export function segmentDistance(a: Point, b: Point, c: Point, d: Point): number {
  if (segmentsTouch(a, b, c, d)) return 0;
  return Math.min(pointSegmentDistance(a, c, d), pointSegmentDistance(b, c, d), pointSegmentDistance(c, a, b), pointSegmentDistance(d, a, b));
}

export function boundaryDistance(inner: Polygon, outer: Polygon): number {
  let best = Infinity;
  for (const [a, b] of edges(inner)) for (const [c, d] of edges(outer)) best = Math.min(best, segmentDistance(a, b, c, d));
  return best;
}

export function polygonInside(inner: Polygon, outer: Polygon): boolean {
  if (inner.some((p) => pointInPolygon(p, outer) < 0)) return false;
  if (outer.some((p) => pointInPolygon(p, inner) > 0)) return false;
  for (const [a, b] of edges(inner)) for (const [c, d] of edges(outer)) if (segmentsCross(a, b, c, d)) return false;
  return true;
}

const centroid = (poly: Polygon): Point => [poly.reduce((s, p) => s + p[0], 0) / poly.length, poly.reduce((s, p) => s + p[1], 0) / poly.length];

export function polygonsOverlap(a: Polygon, b: Polygon): boolean {
  for (const [p, q] of edges(a)) for (const [r, s] of edges(b)) if (segmentsCross(p, q, r, s)) return true;
  if (a.some((p) => pointInPolygon(p, b) > 0) || b.some((p) => pointInPolygon(p, a) > 0)) return true;
  return pointInPolygon(centroid(a), b) > 0 || pointInPolygon(centroid(b), a) > 0;
}

export function rotate(p: Point, angleDeg: number): Point {
  if (angleDeg === 0) return p;
  const t = (angleDeg * Math.PI) / 180, c = Math.cos(t), s = Math.sin(t);
  return [p[0] * c - p[1] * s, p[0] * s + p[1] * c];
}

/** Corners of a module whose top-left is (x, y) in the layout frame, in project coordinates. */
export function moduleFootprint(x: number, y: number, w: number, h: number, angleDeg: number): Polygon {
  return ([[x, y], [x + w, y], [x + w, y + h], [x, y + h]] as Point[]).map((p) => rotate(p, angleDeg));
}

export function moduleIssue(footprint: Polygon, roof: RoofRules): ModuleIssue | null {
  if (!polygonInside(footprint, roof.outline)) return "outside_roof";
  if (boundaryDistance(footprint, roof.outline) < roof.setback - EPS) return "in_setback";
  for (const ob of roof.obstacles) {
    if (polygonsOverlap(footprint, ob.polygon) || polygonInside(ob.polygon, footprint)) return "on_obstacle";
    if (boundaryDistance(footprint, ob.polygon) < ob.clearance - EPS) return "near_obstacle";
  }
  return null;
}

export function modulesOverlap(a: Point, b: Point, w: number, h: number): boolean {
  return Math.abs(a[0] - b[0]) < w - EPS && Math.abs(a[1] - b[1]) < h - EPS;
}

/** Round to the millimetre. Python's round() may differ at an exact half millimetre; that is harmless
 * because the server re-checks every stored position. */
export function roundMm(v: number): number {
  const r = Math.round(v * 1000) / 1000;
  return Object.is(r, -0) ? 0 : r;
}

export function autoFill(roof: RoofRules, w: number, h: number, gapX: number, gapY: number, angleDeg: number, maxModules = 5000): Point[] {
  const frame = roof.outline.map((p) => rotate(p, -angleDeg));
  const minX = Math.min(...frame.map((p) => p[0])) + roof.setback;
  const minY = Math.min(...frame.map((p) => p[1])) + roof.setback;
  const maxX = Math.max(...frame.map((p) => p[0]));
  const maxY = Math.max(...frame.map((p) => p[1]));
  const stepX = w + gapX, stepY = h + gapY;
  if (stepX <= EPS || stepY <= EPS) return [];
  let best: Point[] = [];
  const shifts = [0, 0.25, 0.5, 0.75];
  for (const sx of shifts) {
    for (const sy of shifts) {
      const placed: Point[] = [];
      for (let y = minY + sy * stepY; y + h <= maxY + EPS && placed.length < maxModules; y += stepY) {
        for (let x = minX + sx * stepX; x + w <= maxX + EPS && placed.length < maxModules; x += stepX) {
          const pos: Point = [roundMm(x), roundMm(y)];
          if (moduleIssue(moduleFootprint(pos[0], pos[1], w, h, angleDeg), roof) === null) placed.push(pos);
        }
      }
      if (placed.length > best.length) best = placed;
    }
  }
  return best;
}

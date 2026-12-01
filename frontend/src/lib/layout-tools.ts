// Alignment and measuring helpers for the design studio. Module positions are top-left corners in
// the roof's layout frame (the plan turned by layout.angle_deg), so aligning in that frame keeps
// rows straight however the roof is turned. Kept apart from geometry.ts, which mirrors the server.
// Relative imports only, so Node can test it directly (scripts/layout-tools.test.ts).
import { type Point, type Polygon, rotate } from "./geometry.ts";

const mm = (v: number) => Math.round(v * 1000) / 1000;

export type Align = "left" | "hcenter" | "right" | "top" | "vcenter" | "bottom";
export type Axis = "x" | "y";

const dist = (a: Point, b: Point) => Math.hypot(a[0] - b[0], a[1] - b[1]);

export function closestOnSegment(p: Point, a: Point, b: Point): Point {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const len2 = dx * dx + dy * dy;
  if (len2 === 0) return a;
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2));
  return [a[0] + t * dx, a[1] + t * dy];
}

export type Gap = { from: Point; to: Point; d: number };

/** The shortest line between two polygon outlines (0 long where they touch or cross). */
export function closestBetween(p: Polygon, q: Polygon): Gap {
  let best: Gap = { from: p[0], to: q[0], d: Infinity };
  const consider = (from: Point, to: Point) => {
    const d = dist(from, to);
    if (d < best.d) best = { from, to, d };
  };
  for (let i = 0; i < p.length; i++) {
    const a = p[i], b = p[(i + 1) % p.length];
    for (let j = 0; j < q.length; j++) {
      const c = q[j], e = q[(j + 1) % q.length];
      consider(a, closestOnSegment(a, c, e));
      consider(closestOnSegment(c, a, b), c);
    }
  }
  return best;
}

/** Shortest line from a shape to the roof edge, measured inside the roof. */
export function gapToEdge(shape: Polygon, outline: Polygon): Gap {
  return closestBetween(shape, outline);
}

export function alignModules(mods: Point[], idx: number[], how: Align): Point[] {
  if (idx.length < 2) return mods;
  const axis = how === "left" || how === "hcenter" || how === "right" ? 0 : 1;
  const vals = idx.map((i) => mods[i][axis]);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const target = how === "left" || how === "top" ? lo : how === "right" || how === "bottom" ? hi : (lo + hi) / 2;
  const set = new Set(idx);
  return mods.map((m, i) => (set.has(i) ? (axis === 0 ? [mm(target), m[1]] : [m[0], mm(target)]) : m));
}

/** Spread the selection evenly between its first and last module along an axis. */
export function distributeModules(mods: Point[], idx: number[], axis: Axis): Point[] {
  if (idx.length < 3) return mods;
  const k = axis === "x" ? 0 : 1;
  const order = [...idx].sort((a, b) => mods[a][k] - mods[b][k]);
  const first = mods[order[0]][k], last = mods[order[order.length - 1]][k];
  const step = (last - first) / (order.length - 1);
  const pos = new Map(order.map((i, n) => [i, mm(first + n * step)]));
  return mods.map((m, i) => (pos.has(i) ? (k === 0 ? [pos.get(i)!, m[1]] : [m[0], pos.get(i)!]) : m));
}

/** Close the selection up behind its first module, one module size plus the gap apart. */
export function packModules(mods: Point[], idx: number[], axis: Axis, pitch: number): Point[] {
  if (idx.length < 2) return mods;
  const k = axis === "x" ? 0 : 1;
  const order = [...idx].sort((a, b) => mods[a][k] - mods[b][k]);
  const first = mods[order[0]][k];
  const pos = new Map(order.map((i, n) => [i, mm(first + n * pitch)]));
  return mods.map((m, i) => (pos.has(i) ? (k === 0 ? [pos.get(i)!, m[1]] : [m[0], pos.get(i)!]) : m));
}

/**
 * Pull a module drag onto its neighbours: edge to edge with the set gap, or lined up with them.
 * dx, dy and the result are in the layout frame. Returns the snapped move and the guide lines.
 */
export function snapModuleMove(
  origin: Point[],
  others: Point[],
  dx: number,
  dy: number,
  w: number,
  h: number,
  gapX: number,
  gapY: number,
  tol: number,
): { dx: number; dy: number; snappedX: boolean; snappedY: boolean } {
  if (!others.length || origin.length * others.length > 400_000) return { dx, dy, snappedX: false, snappedY: false };
  let bestX = tol, bestY = tol;
  let sx = dx, sy = dy;
  const offX = [0, w + gapX, -(w + gapX)];
  const offY = [0, h + gapY, -(h + gapY)];
  for (const m of origin) {
    const x = m[0] + dx, y = m[1] + dy;
    for (const o of others) {
      // Only neighbours in reach on the other axis count, so a far row does not tug.
      const nearRow = Math.abs(o[1] - y) < 2 * (h + gapY);
      const nearCol = Math.abs(o[0] - x) < 2 * (w + gapX);
      if (nearRow || nearCol) {
        for (const off of offX) {
          const d = o[0] + off - x;
          if (Math.abs(d) < bestX && (off === 0 ? nearCol || nearRow : nearRow)) {
            bestX = Math.abs(d);
            sx = dx + d;
          }
        }
        for (const off of offY) {
          const d = o[1] + off - y;
          if (Math.abs(d) < bestY && (off === 0 ? nearRow || nearCol : nearCol)) {
            bestY = Math.abs(d);
            sy = dy + d;
          }
        }
      }
    }
  }
  return { dx: Math.round(sx * 1000) / 1000, dy: Math.round(sy * 1000) / 1000, snappedX: bestX < tol, snappedY: bestY < tol };
}

/** Direction of a roof edge as a row angle, folded into -90..90 so rows never turn upside down. */
export function edgeAngle(a: Point, b: Point): number {
  let ang = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;
  if (ang > 90) ang -= 180;
  if (ang <= -90) ang += 180;
  return Math.round(ang * 100) / 100;
}

/** Index of the outline edge nearest a point, and how far it is. */
export function nearestEdge(poly: Polygon, p: Point): { index: number; d: number } {
  let best = { index: -1, d: Infinity };
  poly.forEach((a, i) => {
    const d = dist(p, closestOnSegment(p, a, poly[(i + 1) % poly.length]));
    if (d < best.d) best = { index: i, d };
  });
  return best;
}

/**
 * New positions when the row angle changes: the whole block of modules turns as one piece about
 * its own centre, so it stays where it was on the roof instead of swinging about the plan origin.
 */
export function turnModules(mods: Point[], fromDeg: number, toDeg: number, w: number, h: number): Point[] {
  if (!mods.length) return mods;
  const cx = mods.reduce((s, m) => s + m[0], 0) / mods.length + w / 2;
  const cy = mods.reduce((s, m) => s + m[1], 0) / mods.length + h / 2;
  const target = rotate(rotate([cx, cy], fromDeg), -toDeg);
  const dx = target[0] - cx, dy = target[1] - cy;
  return mods.map(([x, y]) => [mm(x + dx), mm(y + dy)] as Point);
}

export function fmtLen(d: number): string {
  return d < 1 ? `${Math.round(d * 1000)} mm` : `${d.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} m`;
}

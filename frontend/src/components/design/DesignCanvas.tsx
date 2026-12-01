"use client";

// The plan-view drawing surface of the design studio. The SVG viewBox is in metres (x east, y south,
// so north is up), strokes do not scale with zoom, and every edit goes back to the studio through
// onChange so undo, autosave and the live checks see one document.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { attribution, type Basemap, type ImageryConfig, imagerySession, visibleTiles } from "@/lib/basemap";
import { type DesignDoc, fmtM, moduleSize, mm, type RoofDoc } from "@/lib/design";
import { moduleFootprint, type Point, type Polygon, rotate } from "@/lib/geometry";
import { closestBetween, fmtLen, type Gap, nearestEdge, snapModuleMove } from "@/lib/layout-tools";

/** measure: tape between two points. edge: click a roof edge to turn rows along it.
 * basemap: drag the imagery into line with the drawing. calibrate: mark a known length on a photo. */
export type Tool = "select" | "roof" | "obstacle" | "module" | "measure" | "edge" | "basemap" | "calibrate";
export type Selection =
  | { kind: "roof"; roofId: string }
  | { kind: "obstacle"; roofId: string; obstacleId: string }
  | { kind: "modules"; roofId: string; indexes: number[] }
  | null;
export type View = { x: number; y: number; w: number };

type Props = {
  design: DesignDoc;
  editable: boolean;
  tool: Tool;
  snapGrid: boolean;
  snapModules: boolean;
  imagery: ImageryConfig;
  /** Signed link to the uploaded site photo, when the basemap is an image. */
  imageUrl: string | null;
  /** The known-length line being calibrated, drawn until the studio applies or drops it. */
  calibration: [Point, Point] | null;
  view: View;
  selection: Selection;
  badModules: Map<string, Set<number>>;
  onView: (v: View) => void;
  onSelect: (s: Selection) => void;
  /** record=false while a drag is in progress; the studio records one undo step at the end. */
  onChange: (d: DesignDoc, record: boolean) => void;
  onBeginEdit: () => void;
  onDrawn: (kind: "roof" | "obstacle", outline: Point[]) => void;
  onPlaceModule: (p: Point) => void;
  onMessage: (m: string | null) => void;
  onEdgePick: (roofId: string, edgeIndex: number) => void;
  onCalibrate: (line: [Point, Point]) => void;
};

type Drag =
  | { type: "pan"; start: Point; view: View; moved: boolean; clear?: boolean }
  | { type: "vertex"; roofId: string; obstacleId: string | null; index: number; moved: boolean }
  | { type: "modules"; roofId: string; indexes: number[]; start: Point; origin: Point[]; moved: boolean }
  | { type: "basemap"; start: Point; origin: Point; moved: boolean };

const GRID = 0.1;
const SNAP_PX = 10;

const pts = (poly: Point[]) => poly.map((p) => `${p[0]},${p[1]}`).join(" ");
const MAX_GAP_MODULES = 40;

function niceLength(target: number): number {
  const p = 10 ** Math.floor(Math.log10(target));
  for (const m of [1, 2, 5, 10]) if (m * p >= target) return m * p;
  return 10 * p;
}

export function fitView(design: DesignDoc, aspect: number): View {
  const all = design.roofs.flatMap((r) => r.outline);
  if (!all.length) return { x: -2, y: -2, w: 34 };
  const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = Math.max(2, 0.12 * Math.max(maxX - minX, maxY - minY));
  const w = Math.max(maxX - minX + 2 * pad, (maxY - minY + 2 * pad) / aspect, 5);
  return { x: (minX + maxX) / 2 - w / 2, y: (minY + maxY) / 2 - (w * aspect) / 2, w };
}

export default function DesignCanvas(props: Props) {
  const { design, editable, tool, snapGrid, snapModules, imagery, imageUrl, calibration, view, selection, badModules, onView, onSelect, onChange, onBeginEdit, onDrawn, onPlaceModule, onMessage, onEdgePick, onCalibrate } = props;
  const svgRef = useRef<SVGSVGElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 800, h: 560 });
  const [drawing, setDrawing] = useState<Point[]>([]);
  const [hover, setHover] = useState<Point | null>(null);
  const [measures, setMeasures] = useState<[Point, Point][]>([]);
  const [edgeHover, setEdgeHover] = useState<{ roofId: string; index: number } | null>(null);
  // Imagery depends on the screen (pixel ratio), so it is drawn only once the box is measured.
  const [mounted, setMounted] = useState(false);
  const [session, setSession] = useState<string | null>(null);
  const basemap: Basemap | null = design.basemap ?? null;
  const drag = useRef<Drag | null>(null);
  const designRef = useRef(design);
  const viewRef = useRef(view);
  useEffect(() => {
    designRef.current = design;
    viewRef.current = view;
  }, [design, view]);

  const aspect = size.h / size.w;
  const vh = view.w * aspect;
  const ppm = size.w / view.w; // pixels per metre
  const px = (n: number) => n / ppm; // n screen pixels in metres

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => {
      setSize({ w: Math.max(200, e.contentRect.width), h: Math.max(200, e.contentRect.height) });
      setMounted(true);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const needsSession = basemap?.source === "satellite" && imagery.provider === "google";
  useEffect(() => {
    if (!needsSession) return;
    let live = true;
    imagerySession(imagery)
      .then((s) => live && setSession(s))
      .catch((e: unknown) => live && onMessage(e instanceof Error ? e.message : "Could not load satellite imagery."));
    return () => {
      live = false;
    };
  }, [needsSession, imagery, onMessage]);

  const toWorld = useCallback((clientX: number, clientY: number): Point => {
    const svg = svgRef.current;
    const m = svg?.getScreenCTM();
    if (!svg || !m) return [0, 0];
    const p = new DOMPoint(clientX, clientY).matrixTransform(m.inverse());
    return [p.x, p.y];
  }, []);

  // Wheel zoom around the cursor; needs a non-passive listener to stop the page scrolling.
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const v = viewRef.current;
      const [wx, wy] = toWorld(e.clientX, e.clientY);
      const f = Math.exp(Math.max(-0.5, Math.min(0.5, e.deltaY * 0.0015)));
      const w = Math.max(2, Math.min(2000, v.w * f));
      const k = w / v.w;
      onView({ x: wx - (wx - v.x) * k, y: wy - (wy - v.y) * k, w });
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => svg.removeEventListener("wheel", onWheel);
  }, [onView, toWorld]);

  const allVertices = useMemo(
    () => design.roofs.flatMap((r) => [...r.outline, ...r.obstacles.flatMap((o) => o.outline)]),
    [design],
  );
  // The tape also catches module corners, so gaps between panels measure exactly.
  const moduleCorners = useMemo(() => {
    if (tool !== "measure" && tool !== "calibrate") return [];
    return design.roofs.flatMap((r) => {
      const s = moduleSize(design, r);
      return s && r.modules.length <= 2000 ? r.modules.flatMap(([x, y]) => moduleFootprint(x, y, s[0], s[1], r.layout.angle_deg)) : [];
    });
  }, [design, tool]);

  /** Snap to a nearby corner, else to the 10 cm grid, then square up against the reference points. */
  const snap = useCallback(
    (p: Point, refs: Point[], skip?: Point): Point => {
      const tol = SNAP_PX / ppm;
      let best: Point | null = null;
      let bestD = tol;
      for (const v of [...allVertices, ...drawing, ...moduleCorners]) {
        if (v === skip) continue;
        const d = Math.hypot(v[0] - p[0], v[1] - p[1]);
        if (d < bestD) {
          bestD = d;
          best = v;
        }
      }
      if (best) return [best[0], best[1]];
      let [x, y] = snapGrid ? [Math.round(p[0] / GRID) * GRID, Math.round(p[1] / GRID) * GRID] : p;
      for (const r of refs) {
        if (Math.abs(r[0] - x) < tol) x = r[0];
        if (Math.abs(r[1] - y) < tol) y = r[1];
      }
      return [mm(x), mm(y)];
    },
    [allVertices, drawing, moduleCorners, ppm, snapGrid],
  );

  const finishDrawing = useCallback(() => {
    if (drawing.length >= 3) onDrawn(tool === "obstacle" ? "obstacle" : "roof", drawing);
    setDrawing([]);
  }, [drawing, onDrawn, tool]);

  // Drawing keys live here; the studio handles undo, delete and nudging.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!drawing.length && e.key === "Escape" && measures.length && tool === "measure") {
        setMeasures([]);
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      if (!drawing.length) return;
      if (e.key === "Escape") setDrawing([]);
      else if (e.key === "Enter") finishDrawing();
      else if (e.key === "Backspace") setDrawing((d) => d.slice(0, -1));
      else return;
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [drawing.length, finishDrawing, measures.length, tool]);

  const [drawTool, setDrawTool] = useState(tool);
  if (drawTool !== tool) {
    setDrawTool(tool);
    setDrawing([]);
  }

  function updateRoof(d: DesignDoc, roofId: string, fn: (r: RoofDoc) => RoofDoc): DesignDoc {
    return { ...d, roofs: d.roofs.map((r) => (r.id === roofId ? fn(r) : r)) };
  }

  function onPointerDown(e: React.PointerEvent<SVGSVGElement>) {
    if (e.button !== 0 && e.button !== 1) return;
    const w = toWorld(e.clientX, e.clientY);
    const target = (e.target as Element).closest("[data-hit]") as SVGElement | null;
    const hit = target?.dataset;
    (e.currentTarget as SVGSVGElement).setPointerCapture(e.pointerId);
    onMessage(null);

    if (e.button === 1 || e.shiftKey && !hit) {
      drag.current = { type: "pan", start: [e.clientX, e.clientY], view, moved: false };
      return;
    }
    if (tool === "measure" || (editable && tool === "calibrate")) {
      const p = snap(w, drawing.length ? [drawing[0]] : []);
      if (!drawing.length) return setDrawing([p]);
      const line: [Point, Point] = [drawing[0], p];
      setDrawing([]);
      if (Math.hypot(p[0] - line[0][0], p[1] - line[0][1]) < 1e-3) return;
      if (tool === "measure") setMeasures((m) => [...m.slice(-19), line]);
      else onCalibrate(line);
      return;
    }
    if (editable && tool === "edge") {
      if (edgeHover) onEdgePick(edgeHover.roofId, edgeHover.index);
      else onMessage("Click on a roof edge to turn the module rows along it.");
      return;
    }
    if (editable && tool === "basemap") {
      if (!basemap) return;
      if (basemap.locked) return onMessage("The imagery is locked. Unlock it in the Site imagery panel to move it.");
      onBeginEdit();
      drag.current = { type: "basemap", start: w, origin: [basemap.x, basemap.y], moved: false };
      return;
    }
    if (editable && (tool === "roof" || tool === "obstacle")) {
      const p = snap(w, drawing.length ? [drawing[drawing.length - 1], drawing[0]] : []);
      if (drawing.length >= 3 && Math.hypot(p[0] - drawing[0][0], p[1] - drawing[0][1]) < px(SNAP_PX)) return finishDrawing();
      const last = drawing[drawing.length - 1];
      if (last && last[0] === p[0] && last[1] === p[1]) return;
      setDrawing((d) => [...d, p]);
      return;
    }
    if (editable && tool === "module") {
      onPlaceModule(w);
      return;
    }
    // Select tool.
    if (hit?.hit === "vertex" && editable) {
      const roofId = hit.roof!, obstacleId = hit.obstacle || null, index = Number(hit.index);
      if (e.altKey) {
        const remove = (poly: Point[]) => (poly.length > 3 ? poly.filter((_, i) => i !== index) : poly);
        onChange(
          updateRoof(design, roofId, (r) =>
            obstacleId ? { ...r, obstacles: r.obstacles.map((o) => (o.id === obstacleId ? { ...o, outline: remove(o.outline) } : o)) } : { ...r, outline: remove(r.outline) },
          ),
          true,
        );
        return;
      }
      onBeginEdit();
      drag.current = { type: "vertex", roofId, obstacleId, index, moved: false };
      return;
    }
    if (hit?.hit === "midpoint" && editable) {
      const roofId = hit.roof!, obstacleId = hit.obstacle || null, index = Number(hit.index) + 1;
      const p: Point = [mm(w[0]), mm(w[1])];
      const insert = (poly: Point[]) => [...poly.slice(0, index), p, ...poly.slice(index)];
      onBeginEdit();
      onChange(
        updateRoof(design, roofId, (r) =>
          obstacleId ? { ...r, obstacles: r.obstacles.map((o) => (o.id === obstacleId ? { ...o, outline: insert(o.outline) } : o)) } : { ...r, outline: insert(r.outline) },
        ),
        false,
      );
      drag.current = { type: "vertex", roofId, obstacleId, index, moved: true };
      return;
    }
    if (hit?.hit === "module") {
      const roofId = hit.roof!, index = Number(hit.index);
      let indexes = [index];
      if (selection?.kind === "modules" && selection.roofId === roofId) {
        if (e.ctrlKey || e.metaKey) indexes = selection.indexes.includes(index) ? selection.indexes.filter((i) => i !== index) : [...selection.indexes, index];
        else if (selection.indexes.includes(index)) indexes = selection.indexes;
      }
      onSelect({ kind: "modules", roofId, indexes });
      if (editable && indexes.includes(index)) {
        const roof = design.roofs.find((r) => r.id === roofId)!;
        onBeginEdit();
        drag.current = { type: "modules", roofId, indexes, start: w, origin: indexes.map((i) => roof.modules[i]), moved: false };
      }
      return;
    }
    if (hit?.hit === "obstacle") {
      onSelect({ kind: "obstacle", roofId: hit.roof!, obstacleId: hit.obstacle! });
      return;
    }
    if (hit?.hit === "roof") {
      onSelect({ kind: "roof", roofId: hit.roof! });
      drag.current = { type: "pan", start: [e.clientX, e.clientY], view, moved: false };
      return;
    }
    drag.current = { type: "pan", start: [e.clientX, e.clientY], view, moved: false, clear: true };
  }

  function onPointerMove(e: React.PointerEvent<SVGSVGElement>) {
    const w = toWorld(e.clientX, e.clientY);
    if ((tool === "roof" || tool === "obstacle") && editable) {
      setHover(snap(w, drawing.length ? [drawing[drawing.length - 1], drawing[0]] : []));
    } else if (tool === "measure" || (tool === "calibrate" && editable)) {
      setHover(snap(w, drawing.length ? [drawing[0]] : []));
    } else if (hover) setHover(null);
    if (tool === "edge" && editable) {
      let best: { roofId: string; index: number } | null = null;
      let bestD = px(14);
      for (const r of designRef.current.roofs) {
        const e = nearestEdge(r.outline, w);
        if (e.d < bestD) {
          bestD = e.d;
          best = { roofId: r.id, index: e.index };
        }
      }
      if (best?.roofId !== edgeHover?.roofId || best?.index !== edgeHover?.index) setEdgeHover(best);
    }
    const d = drag.current;
    if (!d) return;
    if (d.type === "pan") {
      const dx = e.clientX - d.start[0], dy = e.clientY - d.start[1];
      if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
      if (d.moved) onView({ ...d.view, x: d.view.x - dx / ppm, y: d.view.y - dy / ppm });
      return;
    }
    const cur = designRef.current;
    if (d.type === "basemap") {
      const b = cur.basemap;
      if (!b) return;
      const nx = mm(d.origin[0] + w[0] - d.start[0]), ny = mm(d.origin[1] + w[1] - d.start[1]);
      if (!d.moved && Math.hypot(w[0] - d.start[0], w[1] - d.start[1]) * ppm < 3) return;
      d.moved = true;
      onChange({ ...cur, basemap: { ...b, x: nx, y: ny } }, false);
      return;
    }
    const roof = cur.roofs.find((r) => r.id === d.roofId);
    if (!roof) return;
    if (d.type === "vertex") {
      const poly = d.obstacleId ? roof.obstacles.find((o) => o.id === d.obstacleId)?.outline : roof.outline;
      if (!poly) return;
      const n = poly.length;
      const p = snap(w, [poly[(d.index - 1 + n) % n], poly[(d.index + 1) % n]], poly[d.index]);
      if (p[0] === poly[d.index][0] && p[1] === poly[d.index][1]) return;
      d.moved = true;
      const move = (o: Point[]) => o.map((q, i) => (i === d.index ? p : q));
      onChange(
        updateRoof(cur, d.roofId, (r) =>
          d.obstacleId ? { ...r, obstacles: r.obstacles.map((o) => (o.id === d.obstacleId ? { ...o, outline: move(o.outline) } : o)) } : { ...r, outline: move(r.outline) },
        ),
        false,
      );
      return;
    }
    // Move modules in the roof's layout frame, on a 1 cm step.
    const a = roof.layout.angle_deg;
    const s = rotate(d.start, -a), c = rotate(w, -a);
    let dx = Math.round((c[0] - s[0]) * 100) / 100, dy = Math.round((c[1] - s[1]) * 100) / 100;
    if (!d.moved && Math.abs(dx) * ppm + Math.abs(dy) * ppm < 4) return;
    d.moved = true;
    const msize = moduleSize(cur, roof);
    if (snapModules && msize) {
      const moving = new Set(d.indexes);
      const others = roof.modules.filter((_, i) => !moving.has(i));
      ({ dx, dy } = snapModuleMove(d.origin, others, dx, dy, msize[0], msize[1], roof.layout.gap_x_m, roof.layout.gap_y_m, px(8)));
    }
    const moved = new Map(d.indexes.map((i, k) => [i, [mm(d.origin[k][0] + dx), mm(d.origin[k][1] + dy)] as Point]));
    onChange(updateRoof(cur, d.roofId, (r) => ({ ...r, modules: r.modules.map((m, i) => moved.get(i) ?? m) })), false);
  }

  function onPointerUp() {
    const d = drag.current;
    drag.current = null;
    if (!d) return;
    if (d.type === "pan") {
      if (!d.moved && d.clear && tool === "select") onSelect(null);
      return;
    }
    onChange(designRef.current, d.moved);
  }

  // ---------- drawing ----------
  const fontPx = 11;
  const fs = px(fontPx);
  const showDims = ppm > 6;
  const minor = ppm > 30 ? 0.5 : ppm > 8 ? 1 : ppm > 2 ? 5 : 25;
  const major = minor * (minor === 0.5 ? 2 : 5);
  const scale = niceLength(px(90));
  const selRoofId = selection?.roofId ?? null;

  function edgeDims(poly: Point[], color: string) {
    const ccw = poly.reduce((s, p, i) => s + p[0] * poly[(i + 1) % poly.length][1] - poly[(i + 1) % poly.length][0] * p[1], 0) < 0;
    return (
      <g pointerEvents="none">
        {poly.map((a, i) => {
          const b = poly[(i + 1) % poly.length];
          const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
          if (len * ppm < 36) return null;
          let nx = (b[1] - a[1]) / len, ny = -(b[0] - a[0]) / len;
          if (ccw) [nx, ny] = [-nx, -ny];
          const off = px(12);
          const mx = (a[0] + b[0]) / 2 + nx * off, my = (a[1] + b[1]) / 2 + ny * off;
          let ang = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;
          if (ang > 90) ang -= 180;
          if (ang < -90) ang += 180;
          return (
            <text key={i} x={mx} y={my} fontSize={fs} fill={color} textAnchor="middle" dominantBaseline="middle" transform={`rotate(${ang} ${mx} ${my})`} className="tabular-nums">
              {len.toFixed(2)}
            </text>
          );
        })}
      </g>
    );
  }

  function handles(poly: Point[], roofId: string, obstacleId?: string) {
    const r = px(5);
    return (
      <g>
        {poly.map((a, i) => {
          const b = poly[(i + 1) % poly.length];
          return (
            <circle
              key={`m${i}`}
              data-hit="midpoint"
              data-roof={roofId}
              data-obstacle={obstacleId ?? ""}
              data-index={i}
              cx={(a[0] + b[0]) / 2}
              cy={(a[1] + b[1]) / 2}
              r={r * 0.7}
              className="cursor-copy fill-white stroke-sky-400"
              strokeWidth={1}
              vectorEffect="non-scaling-stroke"
              opacity={0.85}
            >
              <title>Drag to add a corner</title>
            </circle>
          );
        })}
        {poly.map((p, i) => (
          <circle
            key={`v${i}`}
            data-hit="vertex"
            data-roof={roofId}
            data-obstacle={obstacleId ?? ""}
            data-index={i}
            cx={p[0]}
            cy={p[1]}
            r={r}
            className="cursor-move fill-sky-600 stroke-white"
            strokeWidth={1.5}
            vectorEffect="non-scaling-stroke"
          >
            <title>Drag to move · Alt+click to remove</title>
          </circle>
        ))}
      </g>
    );
  }

  /** Dimension lines from the selection to the roof edge, the nearest obstacle and the nearest module. */
  const gaps = useMemo(() => {
    const out: { gap: Gap; tone: "ok" | "bad"; label: string }[] = [];
    if (!selection) return out;
    const roof = design.roofs.find((r) => r.id === selection.roofId);
    if (!roof || roof.outline.length < 3) return out;
    const size = moduleSize(design, roof);
    let shapes: Polygon[] = [];
    let skip = new Set<number>();
    if (selection.kind === "modules" && size && selection.indexes.length <= MAX_GAP_MODULES) {
      shapes = selection.indexes.filter((i) => roof.modules[i]).map((i) => moduleFootprint(roof.modules[i][0], roof.modules[i][1], size[0], size[1], roof.layout.angle_deg));
      skip = new Set(selection.indexes);
    } else if (selection.kind === "obstacle") {
      const o = roof.obstacles.find((x) => x.id === selection.obstacleId);
      if (o) shapes = [o.outline];
    }
    if (!shapes.length) return out;
    const nearest = (targets: Polygon[]) => {
      let best: Gap | null = null;
      for (const s of shapes) for (const t of targets) {
        const g = closestBetween(s, t);
        if (!best || g.d < best.d) best = g;
      }
      return best as Gap | null;
    };
    const edge = nearest([roof.outline]);
    if (edge) {
      const short = roof.setback_m !== null && edge.d < roof.setback_m - 1e-6;
      out.push({ gap: edge, tone: short ? "bad" : "ok", label: `Edge ${fmtLen(edge.d)}${short ? ` · setback ${fmtLen(roof.setback_m!)}` : ""}` });
    }
    if (selection.kind === "modules") {
      let obBest: { g: Gap; clearance: number } | null = null;
      for (const o of roof.obstacles) {
        const g = nearest([o.outline]);
        if (g && (!obBest || g.d < obBest.g.d)) obBest = { g, clearance: o.clearance_m };
      }
      if (obBest && obBest.g.d < 10) {
        const short = obBest.g.d < obBest.clearance - 1e-6;
        out.push({ gap: obBest.g, tone: short ? "bad" : "ok", label: `Obstacle ${fmtLen(obBest.g.d)}` });
      }
      if (size) {
        // Neighbours near the selection only, so big arrays stay quick.
        const reach = Math.max(size[0], size[1]) * 2 + 1;
        const centres = shapes.map((s) => [(s[0][0] + s[2][0]) / 2, (s[0][1] + s[2][1]) / 2]);
        const near: Polygon[] = [];
        roof.modules.forEach(([x, y], i) => {
          if (skip.has(i)) return;
          const fp = moduleFootprint(x, y, size[0], size[1], roof.layout.angle_deg);
          const c = [(fp[0][0] + fp[2][0]) / 2, (fp[0][1] + fp[2][1]) / 2];
          if (centres.some((k) => Math.hypot(k[0] - c[0], k[1] - c[1]) < reach)) near.push(fp);
        });
        const m = near.length ? nearest(near) : null;
        if (m && m.d > 1e-4) out.push({ gap: m, tone: "ok", label: `Module ${fmtLen(m.d)}` });
      }
    } else {
      const others = roof.obstacles.filter((o) => o.id !== (selection.kind === "obstacle" ? selection.obstacleId : "")).map((o) => o.outline);
      const g = others.length ? nearest(others) : null;
      if (g && g.d < 10 && g.d > 1e-4) out.push({ gap: g, tone: "ok", label: `Obstacle ${fmtLen(g.d)}` });
    }
    return out;
  }, [design, selection]);

  function dimLine(from: Point, to: Point, label: string, tone: "ok" | "bad" | "measure" | "calib", key: string | number) {
    const color = tone === "bad" ? "#dc2626" : tone === "measure" ? "#7c3aed" : tone === "calib" ? "#db2777" : "#0369a1";
    const d = Math.hypot(to[0] - from[0], to[1] - from[1]);
    const mx = (from[0] + to[0]) / 2, my = (from[1] + to[1]) / 2;
    const tw = px(label.length * 6.4 + 10), th = px(16);
    return (
      <g key={key} pointerEvents="none">
        <line x1={from[0]} y1={from[1]} x2={to[0]} y2={to[1]} stroke="white" strokeWidth={4} strokeOpacity={0.8} vectorEffect="non-scaling-stroke" />
        <line x1={from[0]} y1={from[1]} x2={to[0]} y2={to[1]} stroke={color} strokeWidth={1.5} strokeDasharray={d * ppm > 12 ? "5 3" : undefined} vectorEffect="non-scaling-stroke" />
        <circle cx={from[0]} cy={from[1]} r={px(2.5)} fill={color} />
        <circle cx={to[0]} cy={to[1]} r={px(2.5)} fill={color} />
        <rect x={mx - tw / 2} y={my - th / 2} width={tw} height={th} rx={px(4)} fill="white" stroke={color} strokeWidth={1} vectorEffect="non-scaling-stroke" />
        <text x={mx} y={my} fontSize={px(11)} fill={color} textAnchor="middle" dominantBaseline="central" className="font-semibold tabular-nums">
          {label}
        </text>
      </g>
    );
  }

  const tiles = useMemo(
    () => (mounted && basemap?.source === "satellite" ? visibleTiles(imagery, basemap, { x: view.x, y: view.y, w: view.w, h: vh }, ppm, session) : []),
    [mounted, basemap, imagery, view, vh, ppm, session],
  );
  const hasImagery = !!basemap && (basemap.source === "image" ? !!imageUrl : tiles.length > 0);

  const cursor = !editable || tool === "select" ? "cursor-default" : tool === "basemap" ? "cursor-move" : tool === "edge" ? "cursor-pointer" : "cursor-crosshair";

  return (
    <div ref={boxRef} className="relative h-full min-h-[420px] w-full overflow-hidden rounded-xl bg-slate-50 ring-1 ring-slate-200">
      <svg
        ref={svgRef}
        role="application"
        aria-label="Roof layout plan. Use the tools above to draw roofs, obstacles and modules."
        width={size.w}
        height={size.h}
        viewBox={`${view.x} ${view.y} ${view.w} ${vh}`}
        className={`block touch-none select-none ${cursor}`}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerLeave={() => setHover(null)}
        onDoubleClick={() => (tool === "roof" || tool === "obstacle") && finishDrawing()}
      >
        <defs>
          <pattern id="grid-minor" width={minor} height={minor} patternUnits="userSpaceOnUse">
            <path d={`M ${minor} 0 L 0 0 0 ${minor}`} fill="none" stroke="#e2e8f0" strokeWidth={1} vectorEffect="non-scaling-stroke" />
          </pattern>
          <pattern id="grid-major" width={major} height={major} patternUnits="userSpaceOnUse">
            <rect width={major} height={major} fill="url(#grid-minor)" />
            <path d={`M ${major} 0 L 0 0 0 ${major}`} fill="none" stroke="#cbd5e1" strokeWidth={1} vectorEffect="non-scaling-stroke" />
          </pattern>
          {design.roofs.map((r) => (
            <clipPath key={r.id} id={`clip-${r.id}`}>
              <polygon points={pts(r.outline)} />
            </clipPath>
          ))}
        </defs>
        <rect x={Math.floor(view.x / major) * major} y={Math.floor(view.y / major) * major} width={view.w + 2 * major} height={vh + 2 * major} fill="url(#grid-major)" pointerEvents="none" />

        {basemap && (
          <g opacity={basemap.opacity} pointerEvents="none">
            {basemap.source === "satellite" &&
              tiles.map((t) => (
                // A hair of overlap hides the seams between tiles.
                <image key={t.key} href={t.url} x={t.x} y={t.y} width={t.w + px(0.6)} height={t.h + px(0.6)} preserveAspectRatio="none" />
              ))}
            {basemap.source === "image" && imageUrl && basemap.width_m && basemap.aspect && (
              <image
                href={imageUrl}
                x={basemap.x}
                y={basemap.y}
                width={basemap.width_m}
                height={basemap.width_m * basemap.aspect}
                preserveAspectRatio="none"
                transform={basemap.rotation_deg ? `rotate(${basemap.rotation_deg} ${basemap.x} ${basemap.y})` : undefined}
              />
            )}
          </g>
        )}

        {design.roofs.map((roof) => {
          const selected = selRoofId === roof.id;
          const size2 = moduleSize(design, roof);
          const bad = badModules.get(roof.id);
          const selModules = selection?.kind === "modules" && selection.roofId === roof.id ? new Set(selection.indexes) : null;
          return (
            <g key={roof.id}>
              <polygon
                data-hit="roof"
                data-roof={roof.id}
                points={pts(roof.outline)}
                className={selected ? "fill-amber-50 stroke-amber-600" : hasImagery ? "fill-white stroke-amber-300" : "fill-white stroke-slate-500"}
                fillOpacity={hasImagery ? 0.12 : 1}
                strokeWidth={selected ? 2.5 : 1.5}
                vectorEffect="non-scaling-stroke"
              />
              {roof.setback_m !== null && roof.setback_m > 0 && (
                <polygon points={pts(roof.outline)} clipPath={`url(#clip-${roof.id})`} fill="none" stroke="#f87171" strokeOpacity={0.18} strokeWidth={2 * roof.setback_m} pointerEvents="none" />
              )}
              {roof.obstacles.map((o) => {
                const osel = selection?.kind === "obstacle" && selection.obstacleId === o.id && selection.roofId === roof.id;
                return (
                  <g key={o.id}>
                    {o.clearance_m > 0 && (
                      <polygon points={pts(o.outline)} fill="none" stroke="#fb923c" strokeOpacity={0.2} strokeWidth={2 * o.clearance_m} strokeLinejoin="round" pointerEvents="none" />
                    )}
                    <polygon
                      data-hit="obstacle"
                      data-roof={roof.id}
                      data-obstacle={o.id}
                      points={pts(o.outline)}
                      className={osel ? "fill-slate-400 stroke-sky-600" : "fill-slate-300 stroke-slate-600"}
                      fillOpacity={hasImagery ? 0.55 : 1}
                      strokeWidth={osel ? 2.5 : 1}
                      vectorEffect="non-scaling-stroke"
                    />
                  </g>
                );
              })}
              {size2 &&
                roof.modules.map(([x, y], i) => {
                  const isBad = bad?.has(i);
                  const isSel = selModules?.has(i);
                  return (
                    <polygon
                      key={i}
                      data-hit="module"
                      data-roof={roof.id}
                      data-index={i}
                      points={pts(moduleFootprint(x, y, size2[0], size2[1], roof.layout.angle_deg))}
                      fill={isBad ? "#fecaca" : isSel ? "#38bdf8" : "#1e3a8a"}
                      fillOpacity={isBad ? 0.95 : 0.88}
                      stroke={isBad ? "#dc2626" : isSel ? "#0369a1" : "#93c5fd"}
                      strokeWidth={isBad || isSel ? 1.5 : 0.75}
                      vectorEffect="non-scaling-stroke"
                      className={tool === "select" ? "cursor-pointer" : undefined}
                    />
                  );
                })}
              {showDims && edgeDims(roof.outline, selected ? "#b45309" : "#64748b")}
              {ppm > 4 && (() => {
                // Name above the roof's top-left corner, clear of modules and obstacles.
                const minX = Math.min(...roof.outline.map((p) => p[0]));
                const minY = Math.min(...roof.outline.map((p) => p[1]));
                return (
                  <text x={minX} y={minY - px(showDims ? 24 : 8)} fontSize={px(12)} pointerEvents="none" className="fill-slate-700 font-semibold">
                    {roof.name}
                  </text>
                );
              })()}
            </g>
          );
        })}

        {editable && tool === "select" && selection?.kind === "roof" && (() => {
          const r = design.roofs.find((x) => x.id === selection.roofId);
          return r ? handles(r.outline, r.id) : null;
        })()}
        {editable && tool === "select" && selection?.kind === "obstacle" && (() => {
          const r = design.roofs.find((x) => x.id === selection.roofId);
          const o = r?.obstacles.find((x) => x.id === selection.obstacleId);
          return r && o ? (
            <>
              {edgeDims(o.outline, "#0369a1")}
              {handles(o.outline, r.id, o.id)}
            </>
          ) : null;
        })()}

        {tool === "edge" && edgeHover && (() => {
          const r = design.roofs.find((x) => x.id === edgeHover.roofId);
          if (!r) return null;
          const a = r.outline[edgeHover.index], b = r.outline[(edgeHover.index + 1) % r.outline.length];
          return <line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke="#16a34a" strokeWidth={5} strokeLinecap="round" vectorEffect="non-scaling-stroke" pointerEvents="none" />;
        })()}
        {tool === "select" && gaps.map((g, i) => dimLine(g.gap.from, g.gap.to, g.label, g.tone, `gap${i}`))}
        {measures.map(([a, b], i) => dimLine(a, b, fmtLen(Math.hypot(b[0] - a[0], b[1] - a[1])), "measure", `ms${i}`))}
        {calibration && dimLine(calibration[0], calibration[1], fmtLen(Math.hypot(calibration[1][0] - calibration[0][0], calibration[1][1] - calibration[0][1])), "calib", "calib")}
        {(tool === "measure" || tool === "calibrate") && drawing.length === 1 && hover && (() => {
          const a = drawing[0];
          const d = Math.hypot(hover[0] - a[0], hover[1] - a[1]);
          const ang = (((Math.atan2(-(hover[1] - a[1]), hover[0] - a[0]) * 180) / Math.PI + 360) % 360).toFixed(0);
          return dimLine(a, hover, `${fmtLen(d)} · ${ang}°`, tool === "measure" ? "measure" : "calib", "live");
        })()}

        {drawing.length > 0 && tool !== "measure" && tool !== "calibrate" && (
          <g pointerEvents="none">
            <polyline points={pts(hover ? [...drawing, hover] : drawing)} fill={tool === "obstacle" ? "#cbd5e1" : "#fef3c7"} fillOpacity={0.5} stroke="#d97706" strokeWidth={2} strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />
            {drawing.map((p, i) => (
              <circle key={i} cx={p[0]} cy={p[1]} r={px(i === 0 ? 6 : 4)} className={i === 0 ? "fill-amber-500" : "fill-amber-700"} />
            ))}
            {hover && (() => {
              const a = drawing[drawing.length - 1];
              const len = Math.hypot(hover[0] - a[0], hover[1] - a[1]);
              return (
                <text x={(a[0] + hover[0]) / 2} y={(a[1] + hover[1]) / 2 - px(10)} fontSize={px(12)} textAnchor="middle" className="fill-amber-800 font-semibold tabular-nums">
                  {fmtM(Math.round(len * 100) / 100)}
                </text>
              );
            })()}
          </g>
        )}
        {hover && <circle cx={hover[0]} cy={hover[1]} r={px(4)} className="fill-none stroke-amber-600" strokeWidth={1.5} vectorEffect="non-scaling-stroke" pointerEvents="none" />}
      </svg>

      {/* North arrow and scale bar sit on top of the drawing. */}
      <div aria-hidden className="pointer-events-none absolute right-3 top-3 flex flex-col items-center rounded-lg bg-white/90 px-2 py-1 text-xs font-semibold text-slate-700 shadow-sm ring-1 ring-slate-200">
        <svg viewBox="0 0 20 24" className="h-6 w-5">
          <path d="M10 1 L17 22 L10 17 L3 22 Z" className="fill-slate-700" />
          <path d="M10 1 L10 17 L3 22 Z" className="fill-slate-400" />
        </svg>
        N
      </div>
      <div aria-hidden className="pointer-events-none absolute bottom-3 left-3 rounded-lg bg-white/90 px-2 py-1 text-xs text-slate-600 shadow-sm ring-1 ring-slate-200">
        <div className="h-1.5 border-x-2 border-b-2 border-slate-700" style={{ width: scale * ppm }} />
        <span className="tabular-nums">{fmtM(scale)}</span>
      </div>
      {basemap?.source === "satellite" && tiles.length > 0 && (
        <div className="pointer-events-none absolute bottom-1 right-2 rounded bg-white/80 px-1.5 text-[10px] text-slate-700">{attribution(imagery)}</div>
      )}
      {measures.length > 0 && (
        <button type="button" onClick={() => setMeasures([])} className="absolute right-3 top-16 rounded-lg bg-white/95 px-2 py-1 text-xs font-medium text-violet-700 shadow-sm ring-1 ring-violet-200 hover:bg-violet-50">
          Clear {measures.length} measurement{measures.length === 1 ? "" : "s"}
        </button>
      )}
      {drawing.length === 0 && (tool === "measure" || tool === "edge" || tool === "basemap" || tool === "calibrate") && (
        <div className="pointer-events-none absolute left-1/2 top-3 -translate-x-1/2 rounded-lg bg-slate-900/85 px-3 py-1.5 text-xs text-white shadow">
          {tool === "measure"
            ? "Click two points to measure. Corners of roofs, obstacles and modules catch the pointer · Esc clears"
            : tool === "edge"
              ? "Click a roof edge to run the module rows parallel to it"
              : tool === "basemap"
                ? "Drag to slide the imagery under the drawing"
                : "Click both ends of a length you know on the photo, such as a wall or the roof edge"}
        </div>
      )}
      {drawing.length === 1 && (tool === "measure" || tool === "calibrate") && (
        <div className="pointer-events-none absolute left-1/2 top-3 -translate-x-1/2 rounded-lg bg-slate-900/85 px-3 py-1.5 text-xs text-white shadow">Click the second point · Esc cancels</div>
      )}
      {drawing.length > 0 && tool !== "measure" && tool !== "calibrate" && (
        <div className="pointer-events-none absolute left-1/2 top-3 -translate-x-1/2 rounded-lg bg-slate-900/85 px-3 py-1.5 text-xs text-white shadow">
          {drawing.length < 3 ? "Click to add corners" : "Click the first corner, double-click or press Enter to finish"} · Backspace undoes a corner · Esc cancels
        </div>
      )}
    </div>
  );
}

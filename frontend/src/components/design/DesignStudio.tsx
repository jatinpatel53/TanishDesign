"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import DesignCanvas, { fitView, type Selection, type Tool, type View } from "@/components/design/DesignCanvas";
import ModulePicker from "@/components/design/ModulePicker";
import { RevisionBadge } from "@/components/projects/ProjectStatusBadge";
import Icon, { type IconName } from "@/components/ui/Icon";
import { type Basemap, type ImageryConfig, newImage, newSatellite, parseLatLon, PROVIDER_LABEL } from "@/lib/basemap";
import { apiCall, apiGet, describeError } from "@/lib/client";
import {
  analyse,
  type DesignDoc,
  type DesignResponse,
  fillRoof,
  fmtM,
  type Issue,
  MODULE_PRESETS,
  type ModuleSpec,
  mm,
  moduleSize,
  newId,
  OBSTACLE_LABEL,
  type ObstacleKind,
  type RoofDoc,
  rectOutline,
} from "@/lib/design";
import { download, layoutSvg, svgToPng } from "@/lib/design-export";
import { area, isSimple, type Point, pointInPolygon, rotate } from "@/lib/geometry";
import { type Align, alignModules, distributeModules, edgeAngle, fmtLen, packModules, turnModules } from "@/lib/layout-tools";
import { type StoredFile, uploadFile } from "@/lib/upload";
import { REVISION_LABEL, revisionLabel, type RevisionStatus } from "@/lib/projects";

type Props = {
  projectId: string;
  projectName: string;
  projectCode: string;
  revisionStatus: RevisionStatus;
  canEdit: boolean;
  initial: DesignResponse;
  imagery: ImageryConfig;
  /** The site's saved latitude and longitude, used to pin satellite imagery. */
  siteLocation: [number, number] | null;
};
type SaveState = "saved" | "dirty" | "saving" | "error" | "conflict";
type History = { past: DesignDoc[]; present: DesignDoc; future: DesignDoc[] };

const HISTORY_LIMIT = 100;
const TOOLS: { key: Tool; label: string; icon: IconName; hint: string; shortcut: string }[] = [
  { key: "select", label: "Select", icon: "pointer", hint: "Select, move corners and modules, drag to pan", shortcut: "V" },
  { key: "roof", label: "Roof", icon: "polygon", hint: "Click the corners of a roof", shortcut: "R" },
  { key: "obstacle", label: "Obstacle", icon: "square", hint: "Click the corners of a tank, stair room or other obstacle", shortcut: "O" },
  { key: "module", label: "Module", icon: "plus", hint: "Click on a roof to place one module", shortcut: "M" },
  { key: "measure", label: "Measure", icon: "ruler", hint: "Click two points to measure a distance", shortcut: "T" },
];
const ALIGN_BUTTONS: { key: Align; label: string }[] = [
  { key: "left", label: "Left" },
  { key: "hcenter", label: "Centre" },
  { key: "right", label: "Right" },
  { key: "top", label: "Top" },
  { key: "vcenter", label: "Middle" },
  { key: "bottom", label: "Bottom" },
];

/** A number field that keeps its own text and reports a number (or null when empty) on blur or Enter. */
function NumField(props: {
  label: string;
  unit?: string;
  value: number | null;
  onCommit: (v: number | null) => void;
  disabled?: boolean;
  min?: number;
  max?: number;
  required?: boolean;
  hint?: string;
}) {
  const { label, unit, value, onCommit, disabled, min, max, required, hint } = props;
  const [text, setText] = useState(value === null ? "" : String(value));
  const [prev, setPrev] = useState(value);
  if (prev !== value) {
    setPrev(value);
    setText(value === null ? "" : String(value));
  }
  const t = text.trim();
  const n = Number(t);
  const invalid = t !== "" && (!/^-?\d+(\.\d+)?$/.test(t) || (min !== undefined && n < min) || (max !== undefined && n > max));
  const missing = required && t === "";
  function commit() {
    if (invalid) return;
    const v = t === "" ? null : n;
    if (v !== value) onCommit(v);
  }
  return (
    <label className="field-label">
      <span className="flex justify-between gap-2">
        {label}
        {unit && <span className="font-normal text-slate-400">{unit}</span>}
      </span>
      <input
        inputMode="decimal"
        value={text}
        disabled={disabled}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && commit()}
        aria-invalid={invalid || missing}
        className={`input tabular-nums ${invalid || missing ? "border-amber-400 ring-amber-100" : ""}`}
      />
      {(invalid || missing || hint) && (
        <span className={`hint ${invalid || missing ? "text-amber-700" : ""}`}>
          {invalid ? `Enter a number${min !== undefined && max !== undefined ? ` from ${min} to ${max}` : ""}` : missing ? "Required before modules can be placed" : hint}
        </span>
      )}
    </label>
  );
}

function Stat({ label, value, tone = "slate" }: { label: string; value: string; tone?: "slate" | "amber" | "red" | "emerald" }) {
  const tones = { slate: "text-slate-900", amber: "text-amber-700", red: "text-red-700", emerald: "text-emerald-700" };
  return (
    <div className="min-w-0 px-3 py-2">
      <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</p>
      <p className={`truncate text-lg font-semibold tabular-nums ${tones[tone]}`}>{value}</p>
    </div>
  );
}

export default function DesignStudio({ projectId, projectName, projectCode, revisionStatus, canEdit, initial, imagery, siteLocation }: Props) {
  const n = initial.revision_number;
  const editable = canEdit && initial.editable;
  const [hist, setHist] = useState<History>({ past: [], present: initial.design, future: [] });
  const design = hist.present;
  const [tool, setTool] = useState<Tool>(initial.design.roofs.length || !editable ? "select" : "roof");
  const [selection, setSelection] = useState<Selection>(initial.design.roofs[0] ? { kind: "roof", roofId: initial.design.roofs[0].id } : null);
  const [view, setView] = useState<View>(() => fitView(initial.design, 0.7));
  const [snapGrid, setSnapGrid] = useState(true);
  const [snapModules, setSnapModules] = useState(true);
  const [calibration, setCalibration] = useState<[Point, Point] | null>(null);
  const [calibLen, setCalibLen] = useState("");
  const calibInput = useRef<HTMLInputElement>(null);
  // Focus the length box once the click that finished the line has settled.
  useEffect(() => {
    if (!calibration) return;
    const t = setTimeout(() => calibInput.current?.focus(), 50);
    return () => clearTimeout(t);
  }, [calibration]);
  const [placeText, setPlaceText] = useState(siteLocation ? `${siteLocation[0]}, ${siteLocation[1]}` : "");
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [save, setSave] = useState<SaveState>("saved");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<Date | null>(null);
  const [rectW, setRectW] = useState("12");
  const [rectD, setRectD] = useState("8");
  const [obKind, setObKind] = useState<ObstacleKind>("water_tank");
  const [obW, setObW] = useState("1.5");
  const [obD, setObD] = useState("1.5");
  const [showIssues, setShowIssues] = useState(true);
  const [picking, setPicking] = useState(false);
  const [exporting, setExporting] = useState(false);
  const canvasBox = useRef<HTMLDivElement>(null);

  const { analysis, badModules } = useMemo(() => analyse(design), [design]);
  const roof = selection ? design.roofs.find((r) => r.id === selection.roofId) ?? null : null;
  const obstacle = selection?.kind === "obstacle" && roof ? roof.obstacles.find((o) => o.id === selection.obstacleId) ?? null : null;
  const basemap = design.basemap ?? null;

  // ---------- history ----------
  const dragBase = useRef<DesignDoc | null>(null);
  const change = useCallback((next: DesignDoc, record = true) => {
    setHist((h) => {
      if (!record) return { ...h, present: next };
      const base = dragBase.current ?? h.present;
      dragBase.current = null;
      if (base === next) return h;
      return { past: [...h.past, base].slice(-HISTORY_LIMIT), present: next, future: [] };
    });
  }, []);
  const beginEdit = useCallback(() => {
    setHist((h) => {
      dragBase.current = h.present;
      return h;
    });
  }, []);
  const onCanvasChange = useCallback(
    (d: DesignDoc, record: boolean) => {
      if (record) change(d, true);
      else if (dragBase.current === null) {
        // A move ended without changing anything.
        setHist((h) => ({ ...h, present: d }));
      } else change(d, false);
    },
    [change],
  );
  const undo = useCallback(() => {
    setHist((h) => (h.past.length ? { past: h.past.slice(0, -1), present: h.past[h.past.length - 1], future: [h.present, ...h.future] } : h));
  }, []);
  const redo = useCallback(() => {
    setHist((h) => (h.future.length ? { past: [...h.past, h.present], present: h.future[0], future: h.future.slice(1) } : h));
  }, []);

  function updateRoof(roofId: string, fn: (r: RoofDoc) => RoofDoc) {
    change({ ...design, roofs: design.roofs.map((r) => (r.id === roofId ? fn(r) : r)) });
  }

  // ---------- autosave ----------
  const designRef = useRef(design);
  const sentRef = useRef(initial.design);
  const versionRef = useRef(initial.lock_version);
  const inFlight = useRef<Promise<boolean> | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const conflictRef = useRef(false);
  const genRef = useRef(0);

  const flush = useCallback((): Promise<boolean> => {
    if (inFlight.current) return inFlight.current;
    const gen = genRef.current;
    const loop = async (): Promise<boolean> => {
      while (designRef.current !== sentRef.current) {
        if (conflictRef.current) return false;
        const sent = designRef.current;
        setSave("saving");
        const res = await apiCall<DesignResponse>("PUT", `/projects/${projectId}/revisions/${n}/design`, { lock_version: versionRef.current, design: sent });
        if (gen !== genRef.current) return false;
        if (!res.ok) {
          if (res.error.code === "revision_conflict") {
            conflictRef.current = true;
            setSave("conflict");
          } else {
            setSave("error");
            setSaveError(describeError(res.error));
          }
          return false;
        }
        versionRef.current = res.data.lock_version;
        sentRef.current = sent;
        setSaveError(null);
        setSavedAt(new Date());
      }
      if (gen === genRef.current) setSave("saved");
      return true;
    };
    inFlight.current = loop().finally(() => {
      inFlight.current = null;
    });
    return inFlight.current;
  }, [projectId, n]);

  useEffect(() => {
    designRef.current = design;
    if (!editable || design === sentRef.current) return;
    if (!conflictRef.current) setSave("dirty");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void flush(), 900);
  }, [design, editable, flush]);

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (designRef.current !== sentRef.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  async function reload() {
    const res = await apiGet<DesignResponse>(`/projects/${projectId}/revisions/${n}/design`);
    if (!res.ok) return setSaveError(describeError(res.error));
    genRef.current += 1;
    conflictRef.current = false;
    if (timer.current) clearTimeout(timer.current);
    sentRef.current = res.data.design;
    versionRef.current = res.data.lock_version;
    setHist({ past: [], present: res.data.design, future: [] });
    setSelection(null);
    setSave("saved");
    setSaveError(null);
  }

  // ---------- actions ----------
  const aspect = () => {
    const el = canvasBox.current;
    return el && el.clientWidth ? el.clientHeight / el.clientWidth : 0.7;
  };
  const fit = (d: DesignDoc = design) => setView(fitView(d, aspect()));
  const zoom = (f: number) => setView((v) => ({ x: v.x + (v.w * (1 - f)) / 2, y: v.y + (v.w * aspect() * (1 - f)) / 2, w: v.w * f }));

  function addRoof(outline: Point[]) {
    const id = newId("roof_");
    const r: RoofDoc = {
      id,
      name: `Roof ${design.roofs.length + 1}`,
      outline,
      tilt_deg: null,
      azimuth_deg: null,
      setback_m: null,
      obstacles: [],
      layout: { orientation: "portrait", angle_deg: 0, gap_x_m: 0.02, gap_y_m: 0.02 },
      modules: [],
    };
    const next = { ...design, roofs: [...design.roofs, r] };
    change(next);
    setSelection({ kind: "roof", roofId: id });
    setTool("select");
    return next;
  }

  function onDrawn(kind: "roof" | "obstacle", outline: Point[]) {
    if (!isSimple(outline)) return setMessage("That outline crosses itself. Draw the corners in order around the shape.");
    if (design.roofs.length >= 20 && kind === "roof") return setMessage("A design can hold up to 20 roofs.");
    if (kind === "roof") return void addRoof(outline);
    const host = design.roofs.find((r) => outline.some((p) => pointInPolygon(p, r.outline) >= 0));
    if (!host) return setMessage("Draw obstacles on a roof.");
    addObstacle(host, outline, "other");
  }

  function addObstacle(host: RoofDoc, outline: Point[], kind: ObstacleKind) {
    if (host.obstacles.length >= 100) return setMessage("A roof can hold up to 100 obstacles.");
    const id = newId("ob_");
    const count = host.obstacles.filter((o) => o.kind === kind).length + 1;
    updateRoof(host.id, (r) => ({ ...r, obstacles: [...r.obstacles, { id, name: `${OBSTACLE_LABEL[kind]} ${count}`, kind, outline, clearance_m: 0.5 }] }));
    setSelection({ kind: "obstacle", roofId: host.id, obstacleId: id });
    setTool("select");
  }

  function addRectRoof() {
    const w = Number(rectW), d = Number(rectD);
    if (!(w > 0.5 && w <= 500 && d > 0.5 && d <= 500)) return setMessage("Enter a width and depth between 0.5 and 500 m.");
    const right = design.roofs.length ? Math.max(...design.roofs.flatMap((r) => r.outline.map((p) => p[0]))) + 3 : 0;
    const top = design.roofs.length ? Math.min(...design.roofs.flatMap((r) => r.outline.map((p) => p[1]))) : 0;
    const next = addRoof(rectOutline(mm(right), mm(top), w, d));
    fit(next);
  }

  function addRectObstacle() {
    if (!roof) return;
    const w = Number(obW), d = Number(obD);
    if (!(w > 0.05 && w <= 100 && d > 0.05 && d <= 100)) return setMessage("Enter an obstacle size between 0.05 and 100 m.");
    const c = roof.outline.reduce((s, p) => [s[0] + p[0] / roof.outline.length, s[1] + p[1] / roof.outline.length], [0, 0]);
    addObstacle(roof, rectOutline(c[0] - w / 2, c[1] - d / 2, w, d), obKind);
  }

  function placeModule(p: Point) {
    if (!design.module) return setMessage("Choose a module first.");
    const host = design.roofs.find((r) => pointInPolygon(p, r.outline) > 0);
    if (!host) return setMessage("Click inside a roof to place a module.");
    if (analysis.module_count >= 5000) return setMessage("A design can hold up to 5,000 modules.");
    const f = rotate(p, -host.layout.angle_deg);
    const size = host.layout.orientation === "portrait" ? [design.module.width_m, design.module.length_m] : [design.module.length_m, design.module.width_m];
    const pos: Point = [mm(f[0] - size[0] / 2), mm(f[1] - size[1] / 2)];
    updateRoof(host.id, (r) => ({ ...r, modules: [...r.modules, pos] }));
    setSelection({ kind: "modules", roofId: host.id, indexes: [host.modules.length] });
  }

  function fill(r: RoofDoc) {
    if (!design.module) return setMessage("Choose a module first.");
    if (r.setback_m === null) return setMessage("Set the fire-access setback for this roof first.");
    const others = analysis.module_count - r.modules.length;
    const modules = fillRoof(design, r).slice(0, Math.max(0, 5000 - others));
    updateRoof(r.id, (x) => ({ ...x, modules }));
    setMessage(modules.length ? null : "No module fits on this roof with the current setback, gaps and obstacles.");
  }

  function setModule(m: ModuleSpec | null) {
    change({ ...design, module: m });
  }

  // ---------- site imagery ----------
  function setBasemap(b: Basemap | null) {
    change({ ...design, basemap: b });
  }

  function viewCentre(): Point {
    return [mm(view.x + view.w / 2), mm(view.y + (view.w * aspect()) / 2)];
  }

  function pinSatellite() {
    const ll = parseLatLon(placeText);
    if (!ll) return setMessage("Enter the latitude and longitude, like 19.0760, 72.8777, or paste a Google Maps link.");
    // Keep the drawing where it is: the pin goes under the middle of the current view.
    setBasemap(newSatellite(ll[0], ll[1], viewCentre()));
    if (!design.roofs.length) setView((v) => ({ x: v.x + v.w / 2 - 30, y: v.y + (v.w * aspect()) / 2 - 30 * aspect(), w: 60 }));
    setMessage(null);
  }

  // The uploaded photo is fetched through a short-lived signed link whenever its file changes.
  const imageFileId = basemap?.source === "image" ? basemap.file_id : null;
  useEffect(() => {
    if (!imageFileId) return;
    let live = true;
    apiGet<StoredFile>(`/organization/files/${imageFileId}`).then((res) => {
      if (!live) return;
      if (res.ok && res.data.download_url) setImageUrl(res.data.download_url);
      else setMessage("Could not load the site photo.");
    });
    return () => {
      live = false;
    };
  }, [imageFileId]);

  async function uploadPhoto(file: File) {
    if (!["image/png", "image/jpeg"].includes(file.type)) return setMessage("Upload a PNG or JPEG image.");
    setUploading(true);
    try {
      const bmp = await createImageBitmap(file);
      const aspectRatio = bmp.height / bmp.width;
      bmp.close();
      const res = await uploadFile("site_image", file);
      if (!res.ok) return setMessage(describeError(res.error));
      // Start 40 m wide; the user then sets the true scale from a length they know.
      const c = viewCentre();
      setBasemap(newImage(res.data.id, 40, Math.round(aspectRatio * 1e6) / 1e6, [mm(c[0] - 20), mm(c[1] - 20 * aspectRatio)]));
      setTool("calibrate");
      setMessage(null);
    } catch {
      setMessage("Could not read that image.");
    } finally {
      setUploading(false);
    }
  }

  function applyCalibration() {
    if (!calibration || !basemap || basemap.source !== "image" || !basemap.width_m) return;
    const real = Number(calibLen);
    const [a, b] = calibration;
    const measured = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!(real > 0 && real <= 1000) || measured <= 0) return setMessage("Enter the real length in metres.");
    const s = real / measured;
    const width = mm(basemap.width_m * s);
    if (width < 1 || width > 2000) return setMessage("That scale makes the photo smaller than 1 m or wider than 2 km. Check the length.");
    // Scale about the first point, so it stays put under the drawing.
    setBasemap({ ...basemap, width_m: width, x: mm(a[0] + (basemap.x - a[0]) * s), y: mm(a[1] + (basemap.y - a[1]) * s) });
    setCalibration(null);
    setCalibLen("");
    setTool("select");
  }

  // ---------- alignment ----------
  function pickEdge(roofId: string, index: number) {
    const r = design.roofs.find((x) => x.id === roofId);
    if (!r) return;
    const ang = edgeAngle(r.outline[index], r.outline[(index + 1) % r.outline.length]);
    const size = moduleSize(design, r);
    updateRoof(roofId, (x) => ({
      ...x,
      layout: { ...x.layout, angle_deg: ang },
      modules: size ? turnModules(x.modules, x.layout.angle_deg, ang, size[0], size[1]) : x.modules,
    }));
    setSelection({ kind: "roof", roofId });
    setTool("select");
  }

  function longestEdge(r: RoofDoc) {
    let best = 0, len = -1;
    r.outline.forEach((a, i) => {
      const b = r.outline[(i + 1) % r.outline.length];
      const l = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (l > len) [best, len] = [i, l];
    });
    pickEdge(r.id, best);
  }

  function arrange(fn: (mods: Point[], idx: number[]) => Point[]) {
    if (selection?.kind !== "modules") return;
    updateRoof(selection.roofId, (r) => ({ ...r, modules: fn(r.modules, selection.indexes) }));
  }

  const deleteSelection = useCallback(() => {
    if (!editable || !selection) return;
    const d = hist.present;
    if (selection.kind === "roof") {
      change({ ...d, roofs: d.roofs.filter((r) => r.id !== selection.roofId) });
      setSelection(null);
    } else if (selection.kind === "obstacle") {
      change({ ...d, roofs: d.roofs.map((r) => (r.id === selection.roofId ? { ...r, obstacles: r.obstacles.filter((o) => o.id !== selection.obstacleId) } : r)) });
      setSelection({ kind: "roof", roofId: selection.roofId });
    } else {
      const drop = new Set(selection.indexes);
      change({ ...d, roofs: d.roofs.map((r) => (r.id === selection.roofId ? { ...r, modules: r.modules.filter((_, i) => !drop.has(i)) } : r)) });
      setSelection({ kind: "roof", roofId: selection.roofId });
    }
  }, [editable, selection, hist.present, change]);

  // Keyboard shortcuts, ignored while typing in a field.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      const mod = e.ctrlKey || e.metaKey;
      const k = e.key.toLowerCase();
      if (mod && k === "z") {
        e.preventDefault();
        if (editable) (e.shiftKey ? redo : undo)();
      } else if (mod && k === "y") {
        e.preventDefault();
        if (editable) redo();
      } else if (mod && k === "a" && roof) {
        e.preventDefault();
        setSelection({ kind: "modules", roofId: roof.id, indexes: roof.modules.map((_, i) => i) });
      } else if (e.key === "Delete" || e.key === "Backspace") {
        e.preventDefault();
        deleteSelection();
      } else if (e.key === "Escape") setSelection(null);
      else if (!mod && editable && ["v", "r", "o", "m"].includes(k)) setTool(({ v: "select", r: "roof", o: "obstacle", m: "module" } as const)[k as "v"]);
      else if (!mod && k === "t") setTool("measure");
      else if (!mod && !editable && k === "v") setTool("select");
      else if (!mod && k === "f") fit();
      else if (editable && selection?.kind === "modules" && e.key.startsWith("Arrow")) {
        e.preventDefault();
        const step = e.shiftKey ? 0.1 : 0.01;
        const dx = e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0;
        const dy = e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0;
        const sel = new Set(selection.indexes);
        updateRoof(selection.roofId, (r) => ({ ...r, modules: r.modules.map((m, i) => (sel.has(i) ? [mm(m[0] + dx), mm(m[1] + dy)] : m)) }));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  function selectIssue(i: Issue) {
    if (!i.roof_id) return;
    if (i.module_index !== null) setSelection({ kind: "modules", roofId: i.roof_id, indexes: [i.module_index] });
    else if (i.obstacle_id) setSelection({ kind: "obstacle", roofId: i.roof_id, obstacleId: i.obstacle_id });
    else setSelection({ kind: "roof", roofId: i.roof_id });
    setTool("select");
  }

  const issueGroups = useMemo(() => {
    const m = new Map<string, { first: Issue; count: number; roofName: string }>();
    for (const i of analysis.issues) {
      const key = `${i.roof_id}|${i.code}|${i.obstacle_id ?? ""}`;
      const g = m.get(key);
      if (g) g.count += 1;
      else m.set(key, { first: i, count: 1, roofName: design.roofs.find((r) => r.id === i.roof_id)?.name ?? "" });
    }
    return [...m.values()];
  }, [analysis.issues, design.roofs]);

  async function exportDrawing(kind: "svg" | "png") {
    setExporting(true);
    try {
      const svg = layoutSvg(design, analysis, {
        projectCode,
        projectName,
        revision: revisionLabel(n),
        revisionStatus: REVISION_LABEL[revisionStatus],
        issuedOn: new Date(),
      });
      const base = `${projectCode}-${revisionLabel(n)}-roof-layout`;
      if (kind === "svg") download(new Blob([svg], { type: "image/svg+xml" }), `${base}.svg`);
      else download(await svgToPng(svg), `${base}.png`);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Could not export the drawing.");
    } finally {
      setExporting(false);
    }
  }

  const presetIndex = design.module?.product_id ? -2 : design.module ? MODULE_PRESETS.findIndex((p) => p.length_m === design.module!.length_m && p.width_m === design.module!.width_m && p.power_w === design.module!.power_w) : -1;
  const saveText: Record<SaveState, [string, string]> = {
    saved: ["text-emerald-700", savedAt ? `Saved ${savedAt.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}` : "All changes saved"],
    dirty: ["text-slate-500", "Unsaved changes…"],
    saving: ["text-slate-500", "Saving…"],
    error: ["text-red-700", "Could not save"],
    conflict: ["text-red-700", "Someone else saved this revision."],
  };

  return (
    <div className="flex min-h-[calc(100vh-7rem)] flex-col gap-3">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <Link href={`/app/projects/${projectId}`} className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-brand">
            <Icon name="back" className="h-4 w-4" />
            {projectCode} · {projectName}
          </Link>
          <div className="mt-0.5 flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold text-slate-900">Roof layout · {revisionLabel(n)}</h1>
            <RevisionBadge status={revisionStatus} />
          </div>
        </div>
        <div className="flex items-center gap-3">
          {editable && (
            <span role="status" aria-live="polite" className={`inline-flex items-center gap-1.5 text-sm ${saveText[save][0]}`}>
              {save === "saved" && <Icon name="check" className="h-4 w-4" />}
              {saveText[save][1]}
              {save === "conflict" && (
                <button type="button" onClick={reload} className="link">Load their version</button>
              )}
            </span>
          )}
          <div className="flex items-center gap-1">
            <button type="button" disabled={exporting || !design.roofs.length} onClick={() => exportDrawing("png")} className="btn btn-secondary btn-sm" title="Download the layout drawing as an image">
              <Icon name="download" className="h-4 w-4" />
              PNG
            </button>
            <button type="button" disabled={exporting || !design.roofs.length} onClick={() => exportDrawing("svg")} className="btn btn-secondary btn-sm" title="Download the layout drawing as a scalable vector file">
              SVG
            </button>
          </div>
          <Link href={`/app/projects/${projectId}`} className="btn btn-primary btn-sm">Done</Link>
        </div>
      </div>
      {saveError && <p role="alert" className="alert-error">{saveError}</p>}
      {!editable && (
        <p className="rounded-lg bg-slate-100 px-3 py-2 text-sm text-slate-600">
          {canEdit ? "This revision is locked, so the layout is read-only. Start a new revision on the project page to change it." : "You can view this layout. Ask a sales or engineering user to change it."}
        </p>
      )}

      {/* Totals band */}
      <section aria-label="Layout totals" className="grid grid-cols-2 divide-slate-100 rounded-xl bg-white ring-1 ring-slate-200 sm:grid-cols-5 sm:divide-x">
        <Stat label="Modules" value={analysis.module_count.toLocaleString("en-IN")} />
        <Stat label="DC capacity" value={analysis.capacity_kwp !== null ? `${analysis.capacity_kwp.toLocaleString("en-IN", { maximumFractionDigits: 3 })} kWp` : "—"} tone="amber" />
        <Stat label="Roof area" value={`${analysis.roof_area_m2.toLocaleString("en-IN")} m²`} />
        <Stat label="Module area" value={`${analysis.module_area_m2.toLocaleString("en-IN")} m²`} />
        <Stat label="Checks" value={analysis.issue_count ? `${analysis.issue_count} to fix` : "All clear"} tone={analysis.issue_count ? "red" : "emerald"} />
      </section>

      <div className="grid flex-1 gap-3 lg:grid-cols-[1fr_20rem]">
        {/* Canvas column */}
        <div className="flex min-h-0 flex-col gap-2">
          <div role="toolbar" aria-label="Drawing tools" className="flex flex-wrap items-center gap-1 rounded-xl bg-white p-1.5 ring-1 ring-slate-200">
            {TOOLS.map((t) => (
              <button
                key={t.key}
                type="button"
                disabled={!editable && t.key !== "select" && t.key !== "measure"}
                onClick={() => setTool(t.key)}
                aria-pressed={tool === t.key}
                title={`${t.hint} (${t.shortcut})`}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition disabled:opacity-40 ${tool === t.key ? "bg-brand text-white shadow-sm" : "text-slate-700 hover:bg-slate-100"}`}
              >
                <Icon name={t.icon} className="h-4 w-4" />
                {t.label}
              </button>
            ))}
            <span className="mx-1 h-6 w-px bg-slate-200" />
            <button type="button" onClick={undo} disabled={!editable || !hist.past.length} title="Undo (Ctrl+Z)" aria-label="Undo" className="rounded-lg p-2 text-slate-700 hover:bg-slate-100 disabled:opacity-40">
              <Icon name="undo" className="h-4 w-4" />
            </button>
            <button type="button" onClick={redo} disabled={!editable || !hist.future.length} title="Redo (Ctrl+Y)" aria-label="Redo" className="rounded-lg p-2 text-slate-700 hover:bg-slate-100 disabled:opacity-40">
              <Icon name="redo" className="h-4 w-4" />
            </button>
            <span className="mx-1 h-6 w-px bg-slate-200" />
            <button type="button" onClick={() => zoom(1 / 1.4)} title="Zoom in" aria-label="Zoom in" className="rounded-lg p-2 text-slate-700 hover:bg-slate-100">
              <Icon name="zoomin" className="h-4 w-4" />
            </button>
            <button type="button" onClick={() => zoom(1.4)} title="Zoom out" aria-label="Zoom out" className="rounded-lg p-2 text-slate-700 hover:bg-slate-100">
              <Icon name="zoomout" className="h-4 w-4" />
            </button>
            <button type="button" onClick={() => fit()} title="Fit to roofs (F)" aria-label="Fit to roofs" className="rounded-lg p-2 text-slate-700 hover:bg-slate-100">
              <Icon name="fit" className="h-4 w-4" />
            </button>
            <label className="ml-auto inline-flex cursor-pointer items-center gap-2 px-2 text-sm text-slate-600">
              <input type="checkbox" checked={snapGrid} onChange={(e) => setSnapGrid(e.target.checked)} className="h-4 w-4 accent-[var(--color-brand)]" />
              Snap to 10 cm
            </label>
            <label className="inline-flex cursor-pointer items-center gap-2 px-2 text-sm text-slate-600" title="While dragging, modules catch their neighbours' edges, one gap apart">
              <input type="checkbox" checked={snapModules} onChange={(e) => setSnapModules(e.target.checked)} className="h-4 w-4 accent-[var(--color-brand)]" />
              Snap modules
            </label>
          </div>
          <div ref={canvasBox} className="relative min-h-[420px] flex-1">
            <div className="absolute inset-0">
              <DesignCanvas
                design={design}
                editable={editable}
                tool={tool}
                snapGrid={snapGrid}
                snapModules={snapModules}
                imagery={imagery}
                imageUrl={imageFileId ? imageUrl : null}
                calibration={calibration}
                view={view}
                selection={selection}
                badModules={badModules}
                onView={setView}
                onSelect={setSelection}
                onChange={onCanvasChange}
                onBeginEdit={beginEdit}
                onDrawn={onDrawn}
                onPlaceModule={placeModule}
                onMessage={setMessage}
                onEdgePick={pickEdge}
                onCalibrate={(line) => {
                  setCalibration(line);
                  setTool("select");
                }}
              />
            </div>
            {message && (
              <div role="alert" className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 shadow ring-1 ring-amber-200">
                <Icon name="alert" className="h-4 w-4" />
                {message}
                <button type="button" onClick={() => setMessage(null)} aria-label="Dismiss" className="ml-1 text-amber-700 hover:text-amber-900">
                  <Icon name="close" className="h-4 w-4" />
                </button>
              </div>
            )}
          </div>
          <p className="text-xs text-slate-500">
            Scroll to zoom, drag empty space to pan. Drag corners to reshape, drag the small dots to add a corner, Alt+click a corner to remove it.
            Ctrl+A selects all modules on a roof; arrow keys nudge them (Shift for 10 cm). Delete removes the selection.
            Selecting a module or obstacle shows its distance to the roof edge and its neighbours; T measures anything.
          </p>
        </div>

        {/* Side panel */}
        <aside className="flex flex-col gap-3 lg:max-h-[calc(100vh-14rem)] lg:overflow-y-auto">
          <section className="card card-body space-y-3">
            <h2 className="section-title flex items-center gap-2"><Icon name="sun" className="h-4 w-4 text-amber-600" />Module</h2>
            {design.module?.product_id ? (
              <div className="rounded-lg bg-emerald-50 px-3 py-2 ring-1 ring-emerald-200">
                <p className="text-sm font-medium text-emerald-900">{design.module.name}</p>
                <p className="text-xs tabular-nums text-emerald-800">
                  {Math.round(design.module.length_m * 1000)} × {Math.round(design.module.width_m * 1000)} mm{design.module.power_w ? ` · ${design.module.power_w} W` : ""} · from the approved datasheet
                </p>
              </div>
            ) : (
              <label className="field-label">
                Type
                <select
                  value={design.module ? String(presetIndex) : ""}
                  disabled={!editable}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (v === "") setModule(null);
                    else if (v === "-1") setModule(design.module ?? { ...MODULE_PRESETS[0], name: "Custom module" });
                    else setModule(MODULE_PRESETS[Number(v)]);
                  }}
                  className="input"
                >
                  <option value="">Choose a module…</option>
                  {MODULE_PRESETS.map((p, i) => (
                    <option key={p.name} value={i}>{p.name}</option>
                  ))}
                  <option value="-1">Custom size</option>
                </select>
              </label>
            )}
            {editable && !picking && (
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={() => setPicking(true)} className="btn btn-secondary btn-sm">
                  <Icon name="box" className="h-4 w-4" />
                  {design.module?.product_id ? "Change module" : "Pick from catalogue"}
                </button>
                {design.module?.product_id && (
                  <button type="button" onClick={() => setModule({ ...MODULE_PRESETS[0], name: "Custom module", length_m: design.module!.length_m, width_m: design.module!.width_m, power_w: design.module!.power_w })} className="btn btn-ghost btn-sm">
                    Use a generic size
                  </button>
                )}
              </div>
            )}
            {picking && (
              <ModulePicker
                onClose={() => setPicking(false)}
                onPick={(m) => {
                  setModule(m);
                  setPicking(false);
                }}
              />
            )}
            {design.module && !design.module.product_id && (
              <div className="grid grid-cols-3 gap-2">
                <NumField label="Length" unit="m" value={design.module.length_m} min={0.3} max={5} disabled={!editable} onCommit={(v) => v !== null && setModule({ ...design.module!, length_m: v, name: "Custom module" })} />
                <NumField label="Width" unit="m" value={design.module.width_m} min={0.3} max={5} disabled={!editable} onCommit={(v) => v !== null && setModule({ ...design.module!, width_m: v, name: "Custom module" })} />
                <NumField label="Power" unit="W" value={design.module.power_w} min={1} max={2000} disabled={!editable} onCommit={(v) => setModule({ ...design.module!, power_w: v, name: "Custom module" })} />
              </div>
            )}
            {design.module && design.module.power_w === null && <p className="hint text-amber-700">Enter the power to see the capacity.</p>}
          </section>

          <section className="card card-body space-y-3" aria-label="Site imagery">
            <h2 className="section-title flex items-center gap-2"><Icon name="layers" className="h-4 w-4 text-brand" />Site imagery</h2>
            {!basemap && (
              <>
                <p className="hint">Show the site from above at true scale, then trace roofs and obstacles over it.</p>
                {imagery.provider ? (
                  <div className="space-y-2">
                    <label className="field-label">
                      Latitude, longitude
                      <input value={placeText} disabled={!editable} onChange={(e) => setPlaceText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && pinSatellite()} placeholder="19.0760, 72.8777 or a Google Maps link" className="input tabular-nums" />
                      <span className="hint">{siteLocation ? "From the site record. Change it if the roof is elsewhere." : "The site has no location saved. Paste it from Google Maps (right-click the roof, click the numbers)."}</span>
                    </label>
                    {editable && (
                      <button type="button" onClick={pinSatellite} className="btn btn-primary w-full">
                        <Icon name="map" className="h-4 w-4" />
                        Show satellite view
                      </button>
                    )}
                  </div>
                ) : (
                  <p className="hint text-amber-700">Satellite view is not set up on this server. Add IMAGERY_PROVIDER and IMAGERY_API_KEY (see operations/SITE_IMAGERY.md), or upload a photo.</p>
                )}
                {editable && (
                  <label className={`btn btn-secondary w-full cursor-pointer ${uploading ? "pointer-events-none opacity-60" : ""}`}>
                    <Icon name="upload" className="h-4 w-4" />
                    {uploading ? "Uploading…" : "Upload a drone photo or screenshot"}
                    <input type="file" accept="image/png,image/jpeg" className="sr-only" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void uploadPhoto(f); }} />
                  </label>
                )}
              </>
            )}
            {basemap && (
              <div className="space-y-3">
                <p className="text-sm text-slate-700">
                  {basemap.source === "satellite"
                    ? `${imagery.provider ? PROVIDER_LABEL[imagery.provider] : "Satellite"} at ${basemap.lat?.toFixed(6)}, ${basemap.lon?.toFixed(6)}. The scale is exact; slide it only to line it up with roofs drawn earlier.`
                    : basemap.width_m ? `Uploaded photo, ${fmtLen(basemap.width_m)} wide.` : "Uploaded photo."}
                </p>
                {basemap.source === "satellite" && !imagery.provider && <p className="hint text-amber-700">Satellite view is switched off on this server, so the imagery is hidden.</p>}
                <label className="field-label">
                  <span className="flex justify-between">Visibility<span className="font-normal tabular-nums text-slate-400">{Math.round(basemap.opacity * 100)} %</span></span>
                  <input
                    type="range"
                    min={0.2}
                    max={1}
                    step={0.05}
                    value={basemap.opacity}
                    onPointerDown={beginEdit}
                    onChange={(e) => onCanvasChange({ ...design, basemap: { ...basemap, opacity: Number(e.target.value) } }, false)}
                    onPointerUp={() => onCanvasChange(designRef.current, true)}
                    onKeyUp={() => onCanvasChange(designRef.current, true)}
                    className="w-full accent-[var(--color-brand)]"
                  />
                </label>
                {basemap.source === "image" && (
                  <NumField label="Turn photo" unit="°" value={basemap.rotation_deg} min={-180} max={180} disabled={!editable || basemap.locked} hint="Turn it until north points up." onCommit={(v) => setBasemap({ ...basemap, rotation_deg: v ?? 0 })} />
                )}
                {calibration && basemap.source === "image" && (
                  <div className="space-y-2 rounded-lg bg-pink-50 p-2 ring-1 ring-pink-200">
                    <p className="text-sm text-pink-900">The line you marked is {fmtLen(Math.hypot(calibration[1][0] - calibration[0][0], calibration[1][1] - calibration[0][1]))} at the current scale. How long is it really?</p>
                    <div className="flex items-end gap-2">
                      <label className="field-label flex-1">Real length (m)<input ref={calibInput} inputMode="decimal" value={calibLen} onChange={(e) => setCalibLen(e.target.value)} onKeyDown={(e) => e.key === "Enter" && applyCalibration()} className="input tabular-nums" /></label>
                      <button type="button" onClick={applyCalibration} className="btn btn-primary">Set scale</button>
                    </div>
                    <button type="button" onClick={() => setCalibration(null)} className="link text-sm">Cancel</button>
                  </div>
                )}
                {editable && (
                  <div className="flex flex-wrap gap-2">
                    {basemap.source === "image" && (
                      <button type="button" disabled={basemap.locked} onClick={() => setTool("calibrate")} aria-pressed={tool === "calibrate"} className="btn btn-secondary btn-sm">
                        <Icon name="ruler" className="h-4 w-4" />
                        Set scale
                      </button>
                    )}
                    <button type="button" disabled={basemap.locked} onClick={() => setTool(tool === "basemap" ? "select" : "basemap")} aria-pressed={tool === "basemap"} className={`btn btn-sm ${tool === "basemap" ? "btn-primary" : "btn-secondary"}`}>
                      Move imagery
                    </button>
                    <button type="button" onClick={() => { setBasemap({ ...basemap, locked: !basemap.locked }); if (tool === "basemap" || tool === "calibrate") setTool("select"); }} className="btn btn-secondary btn-sm">
                      {basemap.locked ? "Unlock" : "Lock"}
                    </button>
                    <button type="button" onClick={() => { setBasemap(null); setCalibration(null); if (tool === "basemap" || tool === "calibrate") setTool("select"); }} className="btn btn-ghost btn-sm text-red-700 hover:bg-red-50">
                      Remove
                    </button>
                  </div>
                )}
              </div>
            )}
          </section>

          {editable && (
            <section className="card card-body space-y-3">
              <h2 className="section-title flex items-center gap-2"><Icon name="polygon" className="h-4 w-4 text-brand" />Add a roof</h2>
              <p className="hint">Draw any shape with the Roof tool, or add a rectangle by size.</p>
              <div className="flex items-end gap-2">
                <label className="field-label flex-1">Width (m)<input inputMode="decimal" value={rectW} onChange={(e) => setRectW(e.target.value)} className="input tabular-nums" /></label>
                <label className="field-label flex-1">Depth (m)<input inputMode="decimal" value={rectD} onChange={(e) => setRectD(e.target.value)} className="input tabular-nums" /></label>
                <button type="button" onClick={addRectRoof} className="btn btn-secondary">Add</button>
              </div>
            </section>
          )}

          {roof && !obstacle && (
            <section className="card card-body space-y-3" aria-label="Roof properties">
              <div className="flex items-center justify-between gap-2">
                <h2 className="section-title truncate">{roof.name}</h2>
                <span className="text-xs tabular-nums text-slate-500">{area(roof.outline).toLocaleString("en-IN", { maximumFractionDigits: 1 })} m² · {roof.modules.length} modules</span>
              </div>
              <label className="field-label">
                Name
                <input key={roof.id} defaultValue={roof.name} disabled={!editable} maxLength={100} onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== roof.name && updateRoof(roof.id, (r) => ({ ...r, name: e.target.value.trim() }))} className="input" />
              </label>
              <NumField
                label="Fire-access setback"
                unit="m"
                value={roof.setback_m}
                min={0}
                max={20}
                required
                disabled={!editable}
                hint="Clear walkway kept free along every roof edge, as your local fire rules require."
                onCommit={(v) => updateRoof(roof.id, (r) => ({ ...r, setback_m: v }))}
              />
              <div className="grid grid-cols-2 gap-2">
                <NumField label="Module tilt" unit="°" value={roof.tilt_deg} min={0} max={90} disabled={!editable} onCommit={(v) => updateRoof(roof.id, (r) => ({ ...r, tilt_deg: v }))} />
                <NumField label="Facing (azimuth)" unit="°" value={roof.azimuth_deg} min={0} max={360} disabled={!editable} hint="180 = south" onCommit={(v) => updateRoof(roof.id, (r) => ({ ...r, azimuth_deg: v }))} />
              </div>
              <fieldset className="space-y-2">
                <legend className="text-sm font-medium text-slate-700">Module rows</legend>
                <div className="grid grid-cols-2 gap-1 rounded-lg bg-slate-100 p-1">
                  {(["portrait", "landscape"] as const).map((o) => (
                    <button
                      key={o}
                      type="button"
                      disabled={!editable}
                      aria-pressed={roof.layout.orientation === o}
                      onClick={() => updateRoof(roof.id, (r) => ({ ...r, layout: { ...r.layout, orientation: o } }))}
                      className={`rounded-md px-2 py-1 text-sm capitalize ${roof.layout.orientation === o ? "bg-white font-medium shadow-sm" : "text-slate-600"}`}
                    >
                      {o}
                    </button>
                  ))}
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <NumField label="Rotate" unit="°" value={roof.layout.angle_deg} min={-180} max={180} disabled={!editable} onCommit={(v) => updateRoof(roof.id, (r) => ({ ...r, layout: { ...r.layout, angle_deg: v ?? 0 } }))} />
                  <NumField label="Side gap" unit="m" value={roof.layout.gap_x_m} min={0} max={20} disabled={!editable} onCommit={(v) => updateRoof(roof.id, (r) => ({ ...r, layout: { ...r.layout, gap_x_m: v ?? 0 } }))} />
                  <NumField label="Row gap" unit="m" value={roof.layout.gap_y_m} min={0} max={20} disabled={!editable} onCommit={(v) => updateRoof(roof.id, (r) => ({ ...r, layout: { ...r.layout, gap_y_m: v ?? 0 } }))} />
                </div>
                {roof.layout.angle_deg !== 0 && <p className="hint">Rows are turned {roof.layout.angle_deg}° from east–west.</p>}
                {editable && (
                  <div className="flex flex-wrap gap-2">
                    <button type="button" onClick={() => setTool(tool === "edge" ? "select" : "edge")} aria-pressed={tool === "edge"} className={`btn btn-sm ${tool === "edge" ? "btn-primary" : "btn-secondary"}`} title="Click a roof edge to run the rows parallel to it">
                      Rows along an edge…
                    </button>
                    <button type="button" onClick={() => longestEdge(roof)} className="btn btn-ghost btn-sm">Longest edge</button>
                  </div>
                )}
              </fieldset>
              {editable && (
                <div className="flex flex-wrap gap-2">
                  <button type="button" onClick={() => fill(roof)} disabled={!design.module || roof.setback_m === null} className="btn btn-primary flex-1">
                    <Icon name="grid" className="h-4 w-4" />
                    Fill with modules
                  </button>
                  {roof.modules.length > 0 && (
                    <button type="button" onClick={() => updateRoof(roof.id, (r) => ({ ...r, modules: [] }))} className="btn btn-secondary">Clear</button>
                  )}
                </div>
              )}
              {editable && (!design.module || roof.setback_m === null) && (
                <p className="hint text-amber-700">{!design.module ? "Choose a module above to fill this roof." : "Set the setback to fill this roof."}</p>
              )}
              {editable && (
                <div className="space-y-2 border-t border-slate-100 pt-3">
                  <p className="text-sm font-medium text-slate-700">Add an obstacle</p>
                  <select value={obKind} onChange={(e) => setObKind(e.target.value as ObstacleKind)} className="input" aria-label="Obstacle type">
                    {(Object.keys(OBSTACLE_LABEL) as ObstacleKind[]).map((k) => (
                      <option key={k} value={k}>{OBSTACLE_LABEL[k]}</option>
                    ))}
                  </select>
                  <div className="flex items-end gap-2">
                    <label className="field-label flex-1">Width (m)<input inputMode="decimal" value={obW} onChange={(e) => setObW(e.target.value)} className="input tabular-nums" /></label>
                    <label className="field-label flex-1">Depth (m)<input inputMode="decimal" value={obD} onChange={(e) => setObD(e.target.value)} className="input tabular-nums" /></label>
                    <button type="button" onClick={addRectObstacle} className="btn btn-secondary">Add</button>
                  </div>
                  <p className="hint">It is placed in the middle of the roof; drag its corners to position it.</p>
                </div>
              )}
              {editable && (
                <button type="button" onClick={deleteSelection} className="btn btn-ghost w-full text-red-700 hover:bg-red-50">
                  <Icon name="trash" className="h-4 w-4" />
                  Delete roof
                </button>
              )}
            </section>
          )}

          {roof && obstacle && (
            <section className="card card-body space-y-3" aria-label="Obstacle properties">
              <div className="flex items-center justify-between gap-2">
                <h2 className="section-title truncate">{obstacle.name ?? OBSTACLE_LABEL[obstacle.kind]}</h2>
                <button type="button" onClick={() => setSelection({ kind: "roof", roofId: roof.id })} className="link text-sm">{roof.name}</button>
              </div>
              <label className="field-label">
                Type
                <select
                  value={obstacle.kind}
                  disabled={!editable}
                  onChange={(e) => updateRoof(roof.id, (r) => ({ ...r, obstacles: r.obstacles.map((o) => (o.id === obstacle.id ? { ...o, kind: e.target.value as ObstacleKind } : o)) }))}
                  className="input"
                >
                  {(Object.keys(OBSTACLE_LABEL) as ObstacleKind[]).map((k) => (
                    <option key={k} value={k}>{OBSTACLE_LABEL[k]}</option>
                  ))}
                </select>
              </label>
              <label className="field-label">
                Name
                <input key={obstacle.id} defaultValue={obstacle.name ?? ""} disabled={!editable} maxLength={100} onBlur={(e) => updateRoof(roof.id, (r) => ({ ...r, obstacles: r.obstacles.map((o) => (o.id === obstacle.id ? { ...o, name: e.target.value.trim() || null } : o)) }))} className="input" />
              </label>
              <NumField
                label="Clearance around it"
                unit="m"
                value={obstacle.clearance_m}
                min={0}
                max={20}
                disabled={!editable}
                hint="Modules keep at least this distance, for access and shade."
                onCommit={(v) => updateRoof(roof.id, (r) => ({ ...r, obstacles: r.obstacles.map((o) => (o.id === obstacle.id ? { ...o, clearance_m: v ?? 0 } : o)) }))}
              />
              <p className="text-xs tabular-nums text-slate-500">{area(obstacle.outline).toLocaleString("en-IN", { maximumFractionDigits: 2 })} m²</p>
              {editable && (
                <button type="button" onClick={deleteSelection} className="btn btn-ghost w-full text-red-700 hover:bg-red-50">
                  <Icon name="trash" className="h-4 w-4" />
                  Delete obstacle
                </button>
              )}
            </section>
          )}

          {selection?.kind === "modules" && roof && selection.indexes.length > 0 && (
            <section className="card card-body space-y-3" aria-label="Selected modules">
              <div className="flex items-center justify-between gap-2">
                <p className="text-sm text-slate-700">{selection.indexes.length} module{selection.indexes.length === 1 ? "" : "s"} selected</p>
                {editable && (
                  <button type="button" onClick={deleteSelection} className="btn btn-ghost btn-sm text-red-700 hover:bg-red-50">
                    <Icon name="trash" className="h-4 w-4" />
                    Delete
                  </button>
                )}
              </div>
              {editable && selection.indexes.length > 1 && (() => {
                const size = moduleSize(design, roof);
                return (
                  <div className="space-y-2">
                    <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Align along the rows</p>
                    <div className="grid grid-cols-3 gap-1">
                      {ALIGN_BUTTONS.map((b) => (
                        <button key={b.key} type="button" onClick={() => arrange((m, i) => alignModules(m, i, b.key))} className="btn btn-secondary btn-sm">{b.label}</button>
                      ))}
                    </div>
                    <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Spacing</p>
                    <div className="grid grid-cols-2 gap-1">
                      <button type="button" disabled={selection.indexes.length < 3} onClick={() => arrange((m, i) => distributeModules(m, i, "x"))} className="btn btn-secondary btn-sm" title="Equal spacing between the first and last module, across">Even across</button>
                      <button type="button" disabled={selection.indexes.length < 3} onClick={() => arrange((m, i) => distributeModules(m, i, "y"))} className="btn btn-secondary btn-sm" title="Equal spacing between the first and last module, down">Even down</button>
                      <button type="button" disabled={!size} onClick={() => size && arrange((m, i) => packModules(m, i, "x", size[0] + roof.layout.gap_x_m))} className="btn btn-secondary btn-sm" title={`Close up side by side with the ${fmtLen(roof.layout.gap_x_m)} side gap`}>Close gaps across</button>
                      <button type="button" disabled={!size} onClick={() => size && arrange((m, i) => packModules(m, i, "y", size[1] + roof.layout.gap_y_m))} className="btn btn-secondary btn-sm" title={`Close up row behind row with the ${fmtLen(roof.layout.gap_y_m)} row gap`}>Close gaps down</button>
                    </div>
                  </div>
                );
              })()}
            </section>
          )}

          <section className="card">
            <button type="button" onClick={() => setShowIssues((x) => !x)} aria-expanded={showIssues} className="flex w-full items-center justify-between gap-2 px-5 py-3 text-left">
              <h2 className="section-title flex items-center gap-2">
                <Icon name={analysis.issue_count ? "alert" : "check"} className={`h-4 w-4 ${analysis.issue_count ? "text-red-600" : "text-emerald-600"}`} />
                Layout checks
              </h2>
              <span className="text-sm text-slate-500">{analysis.issue_count || "None"}</span>
            </button>
            {showIssues && (
              <div className="border-t border-slate-100 px-3 py-2">
                {issueGroups.length === 0 ? (
                  <p className="px-2 py-2 text-sm text-emerald-700">
                    {design.roofs.length ? "Every module is on the roof, outside the setback and clear of obstacles." : "Add a roof to start."}
                  </p>
                ) : (
                  <ul className="space-y-1">
                    {issueGroups.map((g) => (
                      <li key={`${g.first.roof_id}${g.first.code}${g.first.obstacle_id}`}>
                        <button type="button" onClick={() => selectIssue(g.first)} className="w-full rounded-lg px-2 py-1.5 text-left text-sm hover:bg-red-50">
                          <span className="font-medium text-red-800">{g.first.message}</span>
                          {g.count > 1 && <span className="text-red-700"> ×{g.count}</span>}
                          <span className="block text-xs text-slate-500">{g.roofName}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                {analysis.issue_count > 0 && <p className="px-2 pb-1 pt-2 text-xs text-slate-500">The revision cannot go for engineering review until these are fixed.</p>}
              </div>
            )}
          </section>

          {design.roofs.length > 1 && (
            <section className="card card-body">
              <h2 className="section-title mb-2">Roofs</h2>
              <ul className="divide-y divide-slate-100 text-sm">
                {analysis.roofs.map((r) => (
                  <li key={r.id}>
                    <button type="button" onClick={() => setSelection({ kind: "roof", roofId: r.id })} className={`flex w-full justify-between gap-2 py-1.5 text-left hover:text-brand ${selection?.roofId === r.id ? "font-medium text-brand" : ""}`}>
                      <span className="truncate">{r.name}</span>
                      <span className="tabular-nums text-slate-500">{r.module_count} · {r.capacity_kwp !== null ? `${r.capacity_kwp} kWp` : fmtM(r.area_m2).replace(" m", " m²")}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}

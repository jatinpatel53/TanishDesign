// Layout drawing export: a self-contained SVG sheet (plan, dimensions, north arrow, scale bar and a
// title block), and a PNG made from it in the browser. No server round trip and no fonts to load.
import { type Analysis, type DesignDoc, moduleSize, OBSTACLE_LABEL } from "@/lib/design";
import { moduleFootprint, type Point } from "@/lib/geometry";

export type SheetMeta = {
  projectCode: string;
  projectName: string;
  revision: string;
  revisionStatus: string;
  issuedOn: Date;
};

const W = 1600;
const H = 1131; // A-series landscape proportions
const M = 40;
const BLOCK = 380; // title block width
const FONT = "font-family='Inter, Segoe UI, Helvetica, Arial, sans-serif'";

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const f = (n: number) => (Math.round(n * 100) / 100).toString();

function niceLength(target: number): number {
  const p = 10 ** Math.floor(Math.log10(target));
  for (const m of [1, 2, 5, 10]) if (m * p >= target) return m * p;
  return 10 * p;
}

export function layoutSvg(design: DesignDoc, analysis: Analysis, meta: SheetMeta): string {
  const area = { x: M, y: M, w: W - BLOCK - 3 * M, h: H - 2 * M };
  const all = design.roofs.flatMap((r) => r.outline);
  const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
  const minX = all.length ? Math.min(...xs) : 0, maxX = all.length ? Math.max(...xs) : 10;
  const minY = all.length ? Math.min(...ys) : 0, maxY = all.length ? Math.max(...ys) : 10;
  const pad = 70; // room for dimensions
  const s = Math.min((area.w - 2 * pad) / Math.max(maxX - minX, 1), (area.h - 2 * pad) / Math.max(maxY - minY, 1));
  const ox = area.x + area.w / 2 - ((minX + maxX) / 2) * s;
  const oy = area.y + area.h / 2 - ((minY + maxY) / 2) * s;
  const P = (p: Point) => `${f(ox + p[0] * s)},${f(oy + p[1] * s)}`;
  const pts = (poly: Point[]) => poly.map(P).join(" ");
  const out: string[] = [];

  out.push(`<svg xmlns='http://www.w3.org/2000/svg' width='${W}' height='${H}' viewBox='0 0 ${W} ${H}' ${FONT}>`);
  out.push(`<rect width='${W}' height='${H}' fill='#ffffff'/>`);
  out.push(`<rect x='${M / 2}' y='${M / 2}' width='${W - M}' height='${H - M}' fill='none' stroke='#0f172a' stroke-width='2'/>`);
  out.push("<defs>");
  design.roofs.forEach((r, i) => out.push(`<clipPath id='c${i}'><polygon points='${pts(r.outline)}'/></clipPath>`));
  out.push("</defs>");

  design.roofs.forEach((roof, i) => {
    out.push(`<polygon points='${pts(roof.outline)}' fill='#fffbeb' stroke='#b45309' stroke-width='2'/>`);
    if (roof.setback_m && roof.setback_m > 0) {
      out.push(`<polygon points='${pts(roof.outline)}' clip-path='url(#c${i})' fill='none' stroke='#fca5a5' stroke-opacity='0.55' stroke-width='${f(2 * roof.setback_m * s)}'/>`);
    }
    for (const o of roof.obstacles) {
      if (o.clearance_m > 0) out.push(`<polygon points='${pts(o.outline)}' fill='none' stroke='#fdba74' stroke-opacity='0.5' stroke-linejoin='round' stroke-width='${f(2 * o.clearance_m * s)}'/>`);
      out.push(`<polygon points='${pts(o.outline)}' fill='#cbd5e1' stroke='#475569' stroke-width='1.2'/>`);
    }
    const size = moduleSize(design, roof);
    if (size) {
      for (const [x, y] of roof.modules) {
        out.push(`<polygon points='${pts(moduleFootprint(x, y, size[0], size[1], roof.layout.angle_deg))}' fill='#1e3a8a' stroke='#93c5fd' stroke-width='0.8'/>`);
      }
    }
    // Edge dimensions, outside the roof.
    const poly = roof.outline;
    const ccw = poly.reduce((acc, p, k) => acc + p[0] * poly[(k + 1) % poly.length][1] - poly[(k + 1) % poly.length][0] * p[1], 0) < 0;
    poly.forEach((a, k) => {
      const b = poly[(k + 1) % poly.length];
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (len * s < 30) return;
      let nx = (b[1] - a[1]) / len, ny = -(b[0] - a[0]) / len;
      if (ccw) [nx, ny] = [-nx, -ny];
      const mx = ox + ((a[0] + b[0]) / 2) * s + nx * 16, my = oy + ((a[1] + b[1]) / 2) * s + ny * 16;
      let ang = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;
      if (ang > 90) ang -= 180;
      if (ang < -90) ang += 180;
      out.push(`<text x='${f(mx)}' y='${f(my)}' font-size='13' fill='#92400e' text-anchor='middle' dominant-baseline='middle' transform='rotate(${f(ang)} ${f(mx)} ${f(my)})'>${len.toFixed(2)} m</text>`);
    });
    const tx = ox + Math.min(...poly.map((p) => p[0])) * s, ty = oy + Math.min(...poly.map((p) => p[1])) * s - 34;
    out.push(`<text x='${f(tx)}' y='${f(ty)}' font-size='15' font-weight='600' fill='#0f172a'>${esc(roof.name)}</text>`);
  });

  // North arrow and scale bar.
  const nx = area.x + area.w - 40, ny = area.y + 20;
  out.push(`<g transform='translate(${nx} ${ny})'><path d='M0 0 L14 40 L0 30 Z' fill='#0f172a'/><path d='M0 0 L-14 40 L0 30 Z' fill='#94a3b8'/><text x='0' y='60' font-size='16' font-weight='700' text-anchor='middle' fill='#0f172a'>N</text></g>`);
  const sb = niceLength(150 / s);
  const sbx = area.x + 10, sby = area.y + area.h - 20;
  out.push(`<g><rect x='${sbx}' y='${sby - 8}' width='${f((sb * s) / 2)}' height='8' fill='#0f172a'/><rect x='${f(sbx + (sb * s) / 2)}' y='${sby - 8}' width='${f((sb * s) / 2)}' height='8' fill='#fff' stroke='#0f172a'/><text x='${sbx}' y='${sby + 18}' font-size='13' fill='#0f172a'>0</text><text x='${f(sbx + sb * s)}' y='${sby + 18}' font-size='13' text-anchor='middle' fill='#0f172a'>${sb} m</text></g>`);

  // Title block.
  const bx = W - BLOCK - M, by = M;
  const line = (y: number) => out.push(`<line x1='${bx}' y1='${y}' x2='${bx + BLOCK}' y2='${y}' stroke='#cbd5e1'/>`);
  out.push(`<rect x='${bx}' y='${by}' width='${BLOCK}' height='${H - 2 * M}' fill='#f8fafc' stroke='#0f172a' stroke-width='1.5'/>`);
  out.push(`<rect x='${bx}' y='${by}' width='${BLOCK}' height='86' fill='#0f172a'/>`);
  out.push(`<text x='${bx + 20}' y='${by + 36}' font-size='22' font-weight='700' fill='#fbbf24'>Roof layout</text>`);
  out.push(`<text x='${bx + 20}' y='${by + 64}' font-size='14' fill='#e2e8f0'>${esc(meta.projectCode)} · ${esc(meta.revision)} · ${esc(meta.revisionStatus)}</text>`);
  let y = by + 120;
  const row = (label: string, value: string, strong = false) => {
    out.push(`<text x='${bx + 20}' y='${y}' font-size='12' fill='#64748b'>${esc(label.toUpperCase())}</text>`);
    out.push(`<text x='${bx + 20}' y='${y + 22}' font-size='${strong ? 22 : 16}' font-weight='${strong ? 700 : 500}' fill='#0f172a'>${esc(value)}</text>`);
    y += strong ? 58 : 50;
  };
  row("Project", meta.projectName.length > 38 ? meta.projectName.slice(0, 37) + "…" : meta.projectName);
  row("Module", design.module?.name ? (design.module.name.length > 40 ? design.module.name.slice(0, 39) + "…" : design.module.name) : design.module ? `${design.module.length_m} × ${design.module.width_m} m` : "Not chosen");
  if (design.module) row("Module size", `${Math.round(design.module.length_m * 1000)} × ${Math.round(design.module.width_m * 1000)} mm${design.module.power_w ? ` · ${design.module.power_w} W` : ""}`);
  line(y - 18);
  y += 6;
  row("Modules", analysis.module_count.toLocaleString("en-IN"), true);
  row("DC capacity", analysis.capacity_kwp !== null ? `${analysis.capacity_kwp.toLocaleString("en-IN", { maximumFractionDigits: 3 })} kWp` : "—", true);
  row("Roof area (plan)", `${analysis.roof_area_m2.toLocaleString("en-IN")} m²`);
  row("Layout checks", analysis.issue_count ? `${analysis.issue_count} to fix` : "All clear");
  line(y - 18);
  y += 10;
  out.push(`<text x='${bx + 20}' y='${y}' font-size='12' fill='#64748b'>ROOFS</text>`);
  y += 22;
  for (const r of design.roofs.slice(0, 10)) {
    const sum = analysis.roofs.find((x) => x.id === r.id);
    const name = r.name.length > 22 ? r.name.slice(0, 21) + "…" : r.name;
    out.push(`<text x='${bx + 20}' y='${y}' font-size='13' fill='#0f172a'>${esc(name)}</text>`);
    out.push(`<text x='${bx + BLOCK - 20}' y='${y}' font-size='13' text-anchor='end' fill='#334155'>${sum?.module_count ?? 0} · setback ${r.setback_m ?? "—"} m${r.tilt_deg !== null ? ` · ${r.tilt_deg}°` : ""}</text>`);
    y += 22;
  }
  if (design.roofs.length > 10) {
    out.push(`<text x='${bx + 20}' y='${y}' font-size='12' fill='#64748b'>and ${design.roofs.length - 10} more</text>`);
    y += 22;
  }
  const obstacleKinds = [...new Set(design.roofs.flatMap((r) => r.obstacles.map((o) => OBSTACLE_LABEL[o.kind])))];
  // Legend and footer at the bottom of the block.
  let ly = H - M - 170;
  out.push(`<text x='${bx + 20}' y='${ly}' font-size='12' fill='#64748b'>LEGEND</text>`);
  const legend: [string, string, string][] = [
    ["#1e3a8a", "#93c5fd", "PV module"],
    ["#fca5a5", "#fca5a5", "Fire-access setback"],
    ["#cbd5e1", "#475569", obstacleKinds.length ? `Obstacle (${obstacleKinds.slice(0, 3).join(", ")})` : "Obstacle"],
  ];
  for (const [fill, stroke, label] of legend) {
    ly += 24;
    out.push(`<rect x='${bx + 20}' y='${ly - 12}' width='22' height='14' fill='${fill}' stroke='${stroke}'/><text x='${bx + 52}' y='${ly}' font-size='13' fill='#0f172a'>${esc(label)}</text>`);
  }
  out.push(`<line x1='${bx}' y1='${H - M - 52}' x2='${bx + BLOCK}' y2='${H - M - 52}' stroke='#0f172a'/>`);
  out.push(`<text x='${bx + 20}' y='${H - M - 28}' font-size='12' fill='#334155'>Issued ${esc(meta.issuedOn.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }))} · Plan view, dimensions in metres</text>`);
  out.push(`<text x='${bx + 20}' y='${H - M - 10}' font-size='11' fill='#64748b'>Tanish Solar Design Cloud</text>`);
  void y;
  out.push("</svg>");
  return out.join("\n");
}

export function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function svgToPng(svg: string, scale = 2): Promise<Blob> {
  const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
  try {
    const img = new Image();
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error("Could not draw the layout"));
      img.src = url;
    });
    const canvas = document.createElement("canvas");
    canvas.width = W * scale;
    canvas.height = H * scale;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("Canvas is not available");
    ctx.scale(scale, scale);
    ctx.drawImage(img, 0, 0, W, H);
    return await new Promise<Blob>((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Could not make the image"))), "image/png"));
  } finally {
    URL.revokeObjectURL(url);
  }
}

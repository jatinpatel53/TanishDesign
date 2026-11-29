// Types for /api/v1/projects (mirrors backend/app/crm/project_schemas.py).

export type SystemType = "grid_tied" | "hybrid" | "off_grid";
export type ProjectStatus = "draft" | "active" | "on_hold" | "won" | "lost" | "completed" | "archived";
export type RevisionStatus = "draft" | "engineering_review" | "released" | "superseded";

export const ASSUMPTION_KEYS = [
  "capacity_kwp",
  "tilt_deg",
  "azimuth_deg",
  "dc_ac_ratio",
  "specific_yield_kwh_per_kwp",
  "system_losses_pct",
  "degradation_pct_per_year",
  "tariff_per_kwh",
  "tariff_escalation_pct",
  "capex_per_kwp",
] as const;
export type AssumptionKey = (typeof ASSUMPTION_KEYS)[number];
export type Assumptions = Record<AssumptionKey, string | null>;

export type Estimate = {
  annual_generation_kwh: string | null;
  monthly_generation_kwh: string | null;
  lifetime_generation_kwh: string | null;
  annual_savings: string | null;
  lifetime_savings: string | null;
  capex_total: string | null;
  simple_payback_years: string | null;
  inverter_ac_kw: string | null;
  roof_area_needed_m2: string | null;
  consumption_offset_pct: string | null;
};

export type RevisionSummary = {
  id: string;
  revision_number: number;
  status: RevisionStatus;
  created_by_name: string | null;
  created_at: string;
  updated_at: string;
  submitted_at: string | null;
  released_at: string | null;
  released_by_name: string | null;
  release_note: string | null;
};

export type Revision = RevisionSummary & {
  project_id: string;
  lock_version: number;
  editable: boolean;
  assumptions: Assumptions;
  estimate: Estimate;
};

export type ProjectSummary = {
  id: string;
  number: number;
  code: string;
  name: string;
  system_type: SystemType;
  status: ProjectStatus;
  capacity_kwp: string | null;
  customer_id: string;
  customer_name: string;
  site_id: string;
  site_name: string;
  site_city: string | null;
  created_at: string;
  updated_at: string;
};

export type Project = ProjectSummary & {
  notes: string | null;
  currency_code: string | null;
  site_monthly_consumption_kwh: string | null;
  site_roof_area_m2: string | null;
  revisions: RevisionSummary[];
  current_revision: Revision;
};

export type ProjectPage = { items: ProjectSummary[]; next_cursor: string | null };

export const SYSTEM_TYPE_LABEL: Record<SystemType, string> = {
  grid_tied: "Grid-tied (on-grid)",
  hybrid: "Hybrid with battery",
  off_grid: "Off-grid",
};

export const SYSTEM_TYPE_HINT: Record<SystemType, string> = {
  grid_tied: "Net metering with the DISCOM. Most homes and businesses.",
  hybrid: "Grid connection plus battery backup for outages.",
  off_grid: "No grid connection. Battery bank sized for autonomy.",
};

export const STATUS_LABEL: Record<ProjectStatus, string> = {
  draft: "Draft",
  active: "In progress",
  on_hold: "On hold",
  won: "Won",
  lost: "Lost",
  completed: "Completed",
  archived: "Archived",
};

export const STATUS_TONE: Record<ProjectStatus, string> = {
  draft: "bg-slate-100 text-slate-700 ring-slate-500/20",
  active: "bg-sky-50 text-sky-700 ring-sky-600/20",
  on_hold: "bg-amber-50 text-amber-800 ring-amber-600/20",
  won: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  lost: "bg-rose-50 text-rose-700 ring-rose-600/20",
  completed: "bg-teal-50 text-teal-700 ring-teal-600/20",
  archived: "bg-slate-200 text-slate-700 ring-slate-500/20",
};

export const REVISION_LABEL: Record<RevisionStatus, string> = {
  draft: "Draft",
  engineering_review: "In engineering review",
  released: "Released",
  superseded: "Superseded",
};

export const REVISION_TONE: Record<RevisionStatus, string> = {
  draft: "bg-slate-100 text-slate-700 ring-slate-500/20",
  engineering_review: "bg-violet-50 text-violet-700 ring-violet-600/20",
  released: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  superseded: "bg-slate-100 text-slate-500 ring-slate-500/10",
};

type Field = { key: AssumptionKey; label: string; unit: string; hint: string; step: string; group: "system" | "energy" | "money" };

export const ASSUMPTION_FIELDS: Field[] = [
  { key: "capacity_kwp", label: "System capacity", unit: "kWp", hint: "DC size of the solar array.", step: "0.01", group: "system" },
  { key: "dc_ac_ratio", label: "DC to AC ratio", unit: "", hint: "1.1 to 1.3 is typical.", step: "0.01", group: "system" },
  { key: "tilt_deg", label: "Panel tilt", unit: "°", hint: "Close to the site latitude, or roof pitch.", step: "0.1", group: "system" },
  { key: "azimuth_deg", label: "Facing (azimuth)", unit: "°", hint: "180° is due south.", step: "0.1", group: "system" },
  { key: "specific_yield_kwh_per_kwp", label: "Specific yield before losses", unit: "kWh/kWp/yr", hint: "1,500 to 1,800 in most of India.", step: "1", group: "energy" },
  { key: "system_losses_pct", label: "System losses", unit: "%", hint: "Soiling, heat, wiring, inverter. 12 to 18% is typical.", step: "0.1", group: "energy" },
  { key: "degradation_pct_per_year", label: "Panel degradation", unit: "% a year", hint: "From the module warranty, often 0.4 to 0.7%.", step: "0.01", group: "energy" },
  { key: "tariff_per_kwh", label: "Electricity tariff", unit: "₹/kWh", hint: "What the customer pays per unit today.", step: "0.01", group: "money" },
  { key: "tariff_escalation_pct", label: "Tariff increase", unit: "% a year", hint: "Expected yearly rise in the tariff.", step: "0.1", group: "money" },
  { key: "capex_per_kwp", label: "Installed cost", unit: "₹/kWp", hint: "All-in price to the customer, before subsidy.", step: "1", group: "money" },
];

export function revisionLabel(n: number): string {
  return `R${n}`;
}

export function fmtDate(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

export function fmtDateTime(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

/** Short Indian money form: ₹2.5 L, ₹1.2 Cr, from an exact decimal string. */
export function fmtLakh(v: string | null): string | null {
  if (v === null) return null;
  const n = Number(v);
  if (!Number.isFinite(n)) return null;
  if (Math.abs(n) >= 1e7) return `₹${(n / 1e7).toFixed(2).replace(/\.?0+$/, "")} Cr`;
  if (Math.abs(n) >= 1e5) return `₹${(n / 1e5).toFixed(2).replace(/\.?0+$/, "")} L`;
  return `₹${Math.round(n).toLocaleString("en-IN")}`;
}

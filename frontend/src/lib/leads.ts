// Types for /api/v1/leads (mirrors backend/app/leads/schemas.py).
import type { CustomerType, RoofType } from "@/lib/crm";
import type { SystemType } from "@/lib/projects";

export type Stage = "new" | "contacted" | "site_visit" | "proposal" | "negotiation" | "won" | "lost";
export type Priority = "hot" | "warm" | "cold";
export type Source =
  | "web_form"
  | "website"
  | "referral"
  | "walk_in"
  | "phone_call"
  | "whatsapp"
  | "social_media"
  | "advertisement"
  | "exhibition"
  | "partner"
  | "existing_customer"
  | "other";
export type ActivityKind = "note" | "call" | "whatsapp" | "email" | "meeting" | "site_visit";

export type PersonRef = { id: string; name: string };
export type LinkRef = { id: string; label: string };

export type LeadSummary = {
  id: string;
  number: number;
  code: string;
  name: string;
  company: string | null;
  phone: string | null;
  email: string | null;
  city: string | null;
  customer_type: CustomerType;
  source: Source;
  stage: Stage;
  priority: Priority;
  capacity_kwp: string | null;
  estimated_value: string | null;
  assigned_to: PersonRef | null;
  next_follow_up_at: string | null;
  last_contacted_at: string | null;
  created_at: string;
  updated_at: string;
};

export type Activity = {
  id: string;
  kind: string;
  body: string | null;
  details: Record<string, unknown>;
  created_by: PersonRef | null;
  created_at: string;
};

export type Lead = LeadSummary & {
  address: string | null;
  region: string | null;
  postal_code: string | null;
  source_detail: string | null;
  system_type: SystemType | null;
  monthly_bill: string | null;
  monthly_consumption_kwh: string | null;
  roof_type: RoofType | null;
  requirement: string | null;
  lost_reason: string | null;
  closed_at: string | null;
  customer: LinkRef | null;
  site: LinkRef | null;
  project: LinkRef | null;
  converted_at: string | null;
  activities: Activity[];
};

export type LeadPage = { items: LeadSummary[]; total: number; next_offset: number | null };
export type Board = { columns: { stage: Stage; count: number; value: string; items: LeadSummary[] }[] };
export type LeadStats = {
  open: number;
  open_value: string;
  open_kwp: string;
  overdue: number;
  due_today: number;
  unassigned: number;
  new_this_week: number;
  won_90d: number;
  lost_90d: number;
  win_rate_pct: string | null;
  stages: { stage: Stage; count: number; value: string }[];
  sources: { source: Source; leads: number; won: number }[];
};
export type Capture = { enabled: boolean; form_key: string; path: string; intro: string | null; assign_to: PersonRef | null };
export type ImportResult = {
  rows: number;
  valid: number;
  created: number;
  duplicates: number;
  errors: { row: number; message: string }[];
  columns: string[];
};

export const OPEN_STAGES: Stage[] = ["new", "contacted", "site_visit", "proposal", "negotiation"];

export const STAGE_LABEL: Record<Stage, string> = {
  new: "New",
  contacted: "Contacted",
  site_visit: "Site visit",
  proposal: "Proposal sent",
  negotiation: "Negotiation",
  won: "Won",
  lost: "Lost",
};

export const STAGE_TONE: Record<Stage, string> = {
  new: "bg-sky-50 text-sky-700 ring-sky-600/20",
  contacted: "bg-indigo-50 text-indigo-700 ring-indigo-600/20",
  site_visit: "bg-violet-50 text-violet-700 ring-violet-600/20",
  proposal: "bg-amber-50 text-amber-800 ring-amber-600/20",
  negotiation: "bg-orange-50 text-orange-800 ring-orange-600/20",
  won: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  lost: "bg-slate-100 text-slate-600 ring-slate-500/20",
};

export const PRIORITY_LABEL: Record<Priority, string> = { hot: "Hot", warm: "Warm", cold: "Cold" };
export const PRIORITY_TONE: Record<Priority, string> = {
  hot: "bg-red-50 text-red-700 ring-red-600/20",
  warm: "bg-amber-50 text-amber-800 ring-amber-600/20",
  cold: "bg-sky-50 text-sky-700 ring-sky-600/20",
};

export const SOURCE_LABEL: Record<Source, string> = {
  web_form: "Enquiry form",
  website: "Website",
  referral: "Referral",
  walk_in: "Walk-in",
  phone_call: "Phone call",
  whatsapp: "WhatsApp",
  social_media: "Social media",
  advertisement: "Advertisement",
  exhibition: "Exhibition / event",
  partner: "Partner / channel",
  existing_customer: "Existing customer",
  other: "Other",
};
export const SOURCES = Object.keys(SOURCE_LABEL) as Source[];

export const ACTIVITY_LABEL: Record<string, string> = {
  note: "Note",
  call: "Call",
  whatsapp: "WhatsApp",
  email: "Email",
  meeting: "Meeting",
  site_visit: "Site visit",
  created: "Lead added",
  enquired_again: "Enquired again",
  stage_changed: "Stage changed",
  assigned: "Owner changed",
  follow_up_set: "Follow-up planned",
  converted: "Converted",
};
export const LOGGABLE: ActivityKind[] = ["call", "whatsapp", "meeting", "site_visit", "email", "note"];

// Leads; mirror WRITERS in backend/app/leads/router.py. Every member can read; owner and admin
// can delete leads and set up the enquiry form.
export const LEAD_WRITER_ROLES = new Set(["owner", "admin", "sales", "engineer"]);

const IST = "Asia/Kolkata";

/** A date and time in India time, e.g. "4 Dec, 3:30 pm". Fixed zone so server and browser agree. */
export function when(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-IN", { timeZone: IST, day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

export function day(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString("en-IN", { timeZone: IST, day: "numeric", month: "short", year: "numeric" });
}

/** ISO time -> value for <input type="datetime-local">, in India time. */
export function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const t = new Date(new Date(iso).getTime() + 330 * 60_000);
  return t.toISOString().slice(0, 16);
}

/** <input type="datetime-local"> value, read as India time -> ISO with zone. */
export function fromLocalInput(v: string): string | null {
  return v ? new Date(`${v}:00+05:30`).toISOString() : null;
}

/** Quick follow-up choices: later today, tomorrow 10 am, in 3 days, next week (India time). */
export function followUpPresets(now: number): { label: string; iso: string }[] {
  const ist = new Date(now + 330 * 60_000);
  const at = (days: number, hour: number) => {
    const d = new Date(Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate() + days, hour, 0));
    return new Date(d.getTime() - 330 * 60_000).toISOString();
  };
  const inTwoHours = new Date(now + 2 * 3600_000);
  inTwoHours.setMinutes(0, 0, 0);
  return [
    { label: "In 2 hours", iso: inTwoHours.toISOString() },
    { label: "Tomorrow 10 am", iso: at(1, 10) },
    { label: "In 3 days", iso: at(3, 10) },
    { label: "Next week", iso: at(7, 10) },
  ];
}

export type Due = "overdue" | "today" | "later" | null;

export function dueState(iso: string | null, now: number): Due {
  if (!iso) return null;
  const t = new Date(iso).getTime();
  if (t < now) return "overdue";
  const ist = new Date(now + 330 * 60_000);
  const endOfToday = Date.UTC(ist.getUTCFullYear(), ist.getUTCMonth(), ist.getUTCDate() + 1) - 330 * 60_000;
  return t < endOfToday ? "today" : "later";
}

export const DUE_TONE: Record<Exclude<Due, null>, string> = {
  overdue: "text-red-700",
  today: "text-amber-700",
  later: "text-slate-600",
};

/** Rupees with Indian digit grouping, from an exact decimal string. */
export function rupees(v: string | null): string {
  if (v === null) return "";
  const n = Number(v);
  return n.toLocaleString("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
}

/** Phone number for tel: and wa.me links: digits only, with 91 added to a 10-digit Indian number. */
export function phoneDigits(phone: string): string {
  const d = phone.replace(/\D/g, "");
  if (d.length === 10) return `91${d}`;
  if (d.length === 11 && d.startsWith("0")) return `91${d.slice(1)}`;
  return d;
}

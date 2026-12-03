// Mirrors backend/app/billing/router.py and platform.py.
export type Plan = {
  id: string;
  code: string;
  name: string;
  description: string | null;
  status: "draft" | "active" | "retired";
  currency_code: string;
  price_amount: string;
  billing_interval: "month" | "year";
  trial_days: number;
  max_members: number | null;
  max_active_projects: number | null;
  max_documents_per_month: number | null;
  accounting_tier: "none" | "basic" | "advanced";
  is_default: boolean;
  sort_order: number;
};

export type Subscription = {
  id: string;
  plan_code: string;
  plan_name: string;
  status: "incomplete" | "trialing" | "active" | "past_due" | "cancelled" | "expired";
  provider: string | null;
  current_period_start: string;
  current_period_end: string;
  cancel_at_period_end: boolean;
  ended_at: string | null;
  lock_version: number;
  created_at: string;
};

export type Payment = {
  id: string;
  provider: string;
  provider_payment_id: string;
  kind: "charge" | "refund";
  status: "pending" | "captured" | "failed" | "refunded";
  amount: string;
  currency_code: string;
  period_start: string | null;
  period_end: string | null;
  failure_reason: string | null;
  paid_at: string | null;
  created_at: string;
};

export type LimitKey = "members" | "active_projects" | "documents_per_month";
export type Billing = {
  source: "subscription" | "default_plan" | "unlimited";
  plan: Plan | null;
  subscription: Subscription | null;
  open_checkout: Subscription | null;
  limits: Record<LimitKey, { allowed: number | null; used: number }>;
  plans: Plan[];
  payments: Payment[] | null;
  provider: string;
  test_mode: boolean;
  trial_available: boolean;
};

export const LIMIT_LABEL: Record<LimitKey, string> = {
  members: "Team members",
  active_projects: "Active projects",
  documents_per_month: "Documents this month",
};

export const SUB_STATUS: Record<Subscription["status"], { label: string; cls: string }> = {
  incomplete: { label: "Awaiting payment", cls: "bg-slate-100 text-slate-700 ring-slate-200" },
  trialing: { label: "Trial", cls: "bg-sky-50 text-sky-800 ring-sky-200" },
  active: { label: "Active", cls: "bg-emerald-50 text-emerald-800 ring-emerald-200" },
  past_due: { label: "Payment overdue", cls: "bg-amber-50 text-amber-800 ring-amber-200" },
  cancelled: { label: "Cancelled", cls: "bg-slate-100 text-slate-600 ring-slate-200" },
  expired: { label: "Expired", cls: "bg-slate-100 text-slate-600 ring-slate-200" },
};

export function money(amount: string, currency: string): string {
  const n = Number(amount);
  try {
    return new Intl.NumberFormat("en-IN", { style: "currency", currency, maximumFractionDigits: n % 1 ? 2 : 0 }).format(n);
  } catch {
    return `${currency} ${amount}`;
  }
}

export function priceLabel(p: Plan): string {
  if (Number(p.price_amount) === 0) return "Free";
  return `${money(p.price_amount, p.currency_code)} / ${p.billing_interval}`;
}

export const limitText = (n: number | null) => (n === null ? "Unlimited" : n.toLocaleString("en-IN"));

export function day(iso: string | null): string {
  return iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";
}

// Platform admin
export type OrgRow = {
  id: string;
  name: string;
  status: string;
  created_at: string;
  members: number;
  source: Billing["source"];
  plan_code: string | null;
  subscription: Subscription | null;
  usage: Record<LimitKey, number>;
};

export type PaymentEvent = {
  id: string;
  provider: string;
  provider_event_id: string;
  event_type: string;
  organization_id: string | null;
  received_at: string;
  outcome: "processed" | "ignored" | "failed" | null;
  error: string | null;
};

export type Reconciliation = {
  provider: string;
  since: string;
  ok: boolean;
  checked: number;
  missing_locally: string[];
  missing_at_provider: string[];
  mismatched: Record<string, string>[];
};

export const ACCOUNTING_TIER_LABEL: Record<Plan["accounting_tier"], string> = {
  none: "No accounting",
  basic: "Basic accounting",
  advanced: "Advanced accounting",
};

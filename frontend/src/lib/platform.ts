// Mirrors backend/app/platform/router.py (platform owner only).

export type Overview = {
  companies_total: number;
  companies_active: number;
  companies_suspended: number;
  companies_new_30d: number;
  users_total: number;
  users_active: number;
  users_disabled: number;
  users_new_30d: number;
  users_seen_7d: number;
  subscriptions_paying: number;
  subscriptions_trial: number;
  subscriptions_past_due: number;
  subscriptions_granted: number;
  collected_30d: { currency_code: string; amount: string }[];
  failed_payments_30d: number;
  failed_payment_messages_7d: number;
  recent_companies: { id: string; name: string; status: string; created_at: string }[];
};

export type UserStatus = "invited" | "active" | "disabled" | "anonymized";

export type PlatformUser = {
  id: string;
  email: string;
  full_name: string;
  status: UserStatus;
  created_at: string;
  last_seen_at: string | null;
  platform_owner: boolean;
  companies: { organization_id: string; organization_name: string; role: string }[];
};

export type ActivityItem = {
  id: string;
  created_at: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  organization_id: string | null;
  organization_name: string | null;
  actor: { user_id: string; email: string; full_name: string } | null;
  acting_as_platform: boolean;
  metadata: Record<string, unknown>;
};

export type ActivityPage = { items: ActivityItem[]; next_cursor: string | null };

export const STATUS_BADGE: Record<string, string> = {
  active: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  suspended: "bg-red-50 text-red-800 ring-red-200",
  disabled: "bg-red-50 text-red-800 ring-red-200",
  closed: "bg-slate-100 text-slate-600 ring-slate-200",
  invited: "bg-sky-50 text-sky-800 ring-sky-200",
  anonymized: "bg-slate-100 text-slate-500 ring-slate-200",
};

export function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "Never";
}

export type AccountRef = { id: string; code: string; name: string };

export type PlatformBooks = {
  configured: boolean;
  organization_id: string | null;
  organization_name: string | null;
  gst_registration: string | null;
  gst_rate: string | null;
  sac_code: string | null;
  accounts: Record<string, AccountRef>;
  bank_accounts: AccountRef[];
  deferred_balance: string;
  clearing_balance: string;
  posted: number;
  failed: number;
  pending: number;
  companies: { id: string; name: string; legal_name: string; gst_registration: string }[];
};

export type BooksPayment = {
  payment_id: string;
  company: string;
  provider_payment_id: string;
  amount: string;
  currency_code: string;
  status: string;
  paid_at: string | null;
  posting: "posted" | "failed" | "pending" | "not_posted";
  invoice_id: string | null;
  invoice_number: string | null;
  error: string | null;
  attempts: number;
};

export type BooksReconciliation = {
  clearing_balance: string;
  deferred_balance: string;
  unrecognised: string;
  failed: BooksPayment[];
  refunds: BooksPayment[];
  foreign_currency: BooksPayment[];
  recent: BooksPayment[];
};

// Mirrors backend/app/procurement/router.py. Quantities and prices are exact decimal strings.

export type RequestStatus = "draft" | "submitted" | "approved" | "rejected" | "ordered" | "cancelled";
export type OrderStatus = "draft" | "issued" | "partially_received" | "received" | "closed" | "cancelled";

export type RequestSummary = {
  id: string;
  number: number;
  code: string;
  title: string;
  status: RequestStatus;
  needed_by: string | null;
  project_id: string | null;
  project_name: string | null;
  line_count: number;
  quote_count: number;
  requested_by_name: string;
  created_at: string;
};

export type RequestLine = {
  id: string;
  item_id: string;
  item_sku: string;
  item_name: string;
  unit_code: string;
  quantity: string;
  on_hand: string;
  ordered: string;
  note: string | null;
  best_quote_id: string | null;
};

export type QuoteLine = { request_line_id: string; unit_price: string; line_total: string; lead_time_days: number | null; note: string | null };

export type Quote = {
  id: string;
  supplier_id: string;
  supplier_name: string;
  status: "requested" | "received" | "declined";
  currency_code: string | null;
  valid_until: string | null;
  supplier_reference: string | null;
  notes: string | null;
  lines: QuoteLine[];
  quoted_lines: number;
  total: string | null;
  order_id: string | null;
  responded_at: string | null;
  created_at: string;
};

export type OrderSummary = {
  id: string;
  number: number;
  code: string;
  status: OrderStatus;
  supplier_id: string;
  supplier_name: string;
  warehouse_code: string;
  currency_code: string;
  total: string;
  received_percent: number;
  request_id: string | null;
  request_code: string | null;
  expected_date: string | null;
  created_at: string;
};

export type PurchaseRequest = RequestSummary & {
  notes: string | null;
  submitted_at: string | null;
  decided_by_name: string | null;
  decided_at: string | null;
  decision_note: string | null;
  requested_by: string;
  lines: RequestLine[];
  quotes: Quote[];
  orders: OrderSummary[];
};

export type OrderLine = {
  id: string;
  item_id: string;
  item_sku: string;
  item_name: string;
  unit_code: string;
  quantity: string;
  unit_price: string;
  line_total: string;
  received_quantity: string;
  outstanding: string;
};

export type Receipt = {
  movement_id: string;
  line_id: string;
  item_sku: string;
  warehouse_code: string;
  kind: string;
  quantity: string;
  reference: string | null;
  created_by_name: string;
  created_at: string;
};

export type PurchaseOrder = OrderSummary & {
  warehouse_id: string;
  warehouse_name: string;
  quote_id: string | null;
  notes: string | null;
  issued_at: string | null;
  closed_at: string | null;
  close_note: string | null;
  created_by_name: string;
  lines: OrderLine[];
  receipts: Receipt[];
};

export const REQUEST_LABEL: Record<RequestStatus, string> = {
  draft: "Draft",
  submitted: "Awaiting approval",
  approved: "Approved",
  rejected: "Rejected",
  ordered: "Ordered",
  cancelled: "Cancelled",
};

export const ORDER_LABEL: Record<OrderStatus, string> = {
  draft: "Draft",
  issued: "Issued",
  partially_received: "Part received",
  received: "Received",
  closed: "Closed short",
  cancelled: "Cancelled",
};

const SLATE = "bg-slate-100 text-slate-700 ring-slate-500/20";
const AMBER = "bg-amber-50 text-amber-800 ring-amber-600/20";
const SKY = "bg-sky-50 text-sky-700 ring-sky-600/20";
const GREEN = "bg-emerald-50 text-emerald-700 ring-emerald-600/20";
const ROSE = "bg-rose-50 text-rose-700 ring-rose-600/20";
const GREY = "bg-slate-200 text-slate-600 ring-slate-500/20";

export const TONE: Record<RequestStatus | OrderStatus, string> = {
  draft: SLATE,
  submitted: AMBER,
  approved: SKY,
  rejected: ROSE,
  ordered: GREEN,
  cancelled: GREY,
  issued: SKY,
  partially_received: AMBER,
  received: GREEN,
  closed: GREY,
};

export const REQUESTER_ROLES = new Set(["owner", "admin", "engineer", "sales", "procurement", "warehouse"]);
export const APPROVER_ROLES = new Set(["owner", "admin"]);
export const BUYER_ROLES = new Set(["owner", "admin", "procurement"]);
export const RECEIVER_ROLES = new Set(["owner", "admin", "procurement", "warehouse"]);

export function money(v: string | null, currency = "INR"): string {
  if (v === null) return "—";
  const n = Number(v);
  const s = n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return currency === "INR" ? `₹${s}` : `${currency} ${s}`;
}

export function unitPrice(v: string, currency = "INR"): string {
  const s = Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 6 });
  return currency === "INR" ? `₹${s}` : `${currency} ${s}`;
}

export function day(v: string | null): string {
  if (!v) return "—";
  return new Date(v.length === 10 ? `${v}T00:00:00` : v).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

// Supplier marketplace (ADR-0004). Types mirror backend/app/market/schemas.py.
// Companies see one price per unit (the supplier's price plus the platform margin); suppliers see
// their own prices and payouts; only the platform owner sees both.

export type ProductRef = { id: string; description: string; manufacturer: string | null; model: string; hsn_code: string | null };
export type Party = { id: string; name: string };

export type BuyerListing = {
  id: string;
  product: ProductRef;
  supplier: Party;
  price: string;
  gst_rate_bps: number;
  min_order_qty: string;
  stock_qty: string | null;
  lead_time_days: number | null;
  note: string | null;
};
export type ListingPage = { items: BuyerListing[]; next_offset: number | null };
export type DirectoryEntry = { id: string; name: string; about: string | null; listings: number };

export type SupplierListing = {
  id: string;
  product: ProductRef;
  unit_price: string;
  gst_rate_bps: number;
  min_order_qty: string;
  stock_qty: string | null;
  lead_time_days: number | null;
  note: string | null;
  status: "active" | "paused";
  updated_at: string;
};

export type SupplierStatus = "pending" | "approved" | "rejected" | "suspended";
export type Profile = {
  organization_id: string;
  name: string;
  legal_name: string;
  gstin: string;
  contact_email: string;
  contact_phone: string;
  address: string;
  about: string | null;
  status: SupplierStatus;
  review_note: string | null;
  reviewed_at: string | null;
  payout_ready: boolean;
  created_at: string;
};
export type SupplierSummary = {
  profile: Profile;
  active_listings: number;
  rfqs_to_answer: number;
  orders_to_accept: number;
  orders_to_ship: number;
  paid_out_30d: string;
};

export type RfqLine = { id: string; line_no: number; product: ProductRef; quantity: string; note: string | null };
export type RfqStatus = "open" | "awarded" | "closed" | "cancelled";
export type BuyerProposal = {
  id: string;
  supplier: Party;
  status: "submitted" | "withdrawn" | "accepted" | "lost";
  valid_until: string;
  lead_time_days: number | null;
  note: string | null;
  lines: { rfq_line_id: string; price: string; gst_rate_bps: number; amount: string }[];
  subtotal: string;
  gst: string;
  total: string;
  order_id: string | null;
  updated_at: string;
};
export type BuyerRfq = {
  id: string;
  number: number;
  title: string;
  delivery_location: string;
  needed_by: string | null;
  closes_at: string;
  note: string | null;
  status: RfqStatus;
  invited: number;
  proposals_count: number;
  created_at: string;
};
export type BuyerRfqDetail = BuyerRfq & { lines: RfqLine[]; proposals: BuyerProposal[] };

export type SupplierProposal = {
  id: string;
  status: BuyerProposal["status"];
  valid_until: string;
  lead_time_days: number | null;
  note: string | null;
  lines: { rfq_line_id: string; unit_price: string; gst_rate_bps: number }[];
  updated_at: string;
};
export type SupplierRfq = {
  id: string;
  number: number;
  title: string;
  delivery_location: string;
  needed_by: string | null;
  closes_at: string;
  note: string | null;
  status: RfqStatus;
  open_for_proposals: boolean;
  my_proposal_status: BuyerProposal["status"] | null;
  invited_at: string;
};
export type SupplierRfqDetail = SupplierRfq & { lines: RfqLine[]; my_proposal: SupplierProposal | null };

export type OrderStatus =
  | "awaiting_payment"
  | "paid"
  | "accepted"
  | "shipped"
  | "disputed"
  | "delivered"
  | "settled"
  | "cancelled"
  | "refunded";
export type Timeline = Record<
  "created_at" | "paid_at" | "accepted_at" | "shipped_at" | "disputed_at" | "delivered_at" | "settled_at" | "refunded_at" | "cancelled_at",
  string | null
>;
type OrderBase = {
  id: string;
  number: number;
  status: OrderStatus;
  currency_code: string;
  delivery_address: string;
  contact_name: string;
  contact_phone: string;
  buyer_note: string | null;
  shipment_note: string | null;
  dispute_note: string | null;
  cancel_reason: string | null;
  from_rfq: boolean;
  timeline: Timeline;
};
export type BuyerOrder = OrderBase & {
  supplier: Party;
  lines: { line_no: number; product_id: string; description: string; hsn_code: string | null; quantity: string; price: string; gst_rate_bps: number; amount: string }[];
  subtotal: string;
  gst: string;
  total: string;
  payment_url: string | null;
  payment_expires_at: string | null;
  test_mode: boolean;
};
type SupplierLine = {
  line_no: number;
  product_id: string;
  description: string;
  hsn_code: string | null;
  quantity: string;
  unit_price: string;
  gst_rate_bps: number;
  goods_amount: string;
  goods_gst: string;
};
export type SupplierOrder = OrderBase & {
  buyer: Party;
  lines: SupplierLine[];
  goods_amount: string;
  goods_gst: string;
  tcs_amount: string;
  tds_amount: string;
  payout_amount: string;
  payout_note: string | null;
};
export type PlatformOrder = OrderBase & {
  buyer: Party;
  supplier: Party;
  lines: (SupplierLine & { fee_amount: string })[];
  commission_bps: number;
  fee_gst_bps: number;
  gst_tcs_bps: number;
  income_tax_tds_bps: number;
  goods_amount: string;
  goods_gst: string;
  fee_amount: string;
  fee_gst: string;
  total_amount: string;
  tcs_amount: string;
  tds_amount: string;
  payout_amount: string;
  provider: string;
  payment_id: string | null;
  transfer_id: string | null;
  refund_id: string | null;
  settle_error: string | null;
};

export type PlatformSupplier = {
  organization_id: string;
  name: string;
  account_status: string;
  legal_name: string;
  gstin: string;
  contact_email: string;
  contact_phone: string;
  address: string;
  about: string | null;
  status: SupplierStatus;
  review_note: string | null;
  reviewed_at: string | null;
  payout_account_id: string | null;
  listings: number;
  orders: number;
  created_at: string;
};
export type MarketSettings = {
  commission_bps: number;
  fee_gst_bps: number;
  gst_tcs_bps: number;
  income_tax_tds_bps: number;
  auto_release_days: number;
  updated_at: string;
};
export type MarketSummary = {
  suppliers_pending: number;
  suppliers_approved: number;
  active_listings: number;
  open_rfqs: number;
  orders_by_status: Record<string, number>;
  sales_30d: string;
  margin_30d: string;
  fee_gst_30d: string;
  withheld_30d: string;
  held_for_suppliers: string;
  payouts_failing: number;
};

// ---------------------------------------------------------------- roles (mirror app/market/deps.py)
export const BUYER_ROLES = new Set(["owner", "admin", "procurement"]);
export const RECEIVER_ROLES = new Set(["owner", "admin", "procurement", "warehouse"]);
export const SELLER_ROLES = new Set(["owner", "admin", "sales"]);

// ---------------------------------------------------------------- formatting
const INR = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2 });
export const inr = (v: string | number | null | undefined) => (v === null || v === undefined || v === "" ? "—" : INR.format(Number(v)));
export const pct = (bps: number) => `${(bps / 100).toLocaleString("en-IN", { maximumFractionDigits: 2 })}%`;
export const qty = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
export const when = (v: string | null) =>
  v ? new Date(v).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" }) : "—";
export const day = (v: string | null) => (v ? new Date(v).toLocaleDateString("en-IN", { dateStyle: "medium", timeZone: "Asia/Kolkata" }) : "—");

/** GST rates a supplier can pick (basis points). */
export const GST_RATES = [0, 500, 1200, 1800, 2800, 4000];

export const ORDER_LABEL: Record<OrderStatus, string> = {
  awaiting_payment: "Awaiting payment",
  paid: "Paid, waiting for supplier",
  accepted: "Accepted by supplier",
  shipped: "Shipped",
  disputed: "Problem reported",
  delivered: "Delivered",
  settled: "Completed",
  cancelled: "Cancelled",
  refunded: "Refunded",
};
/** What the supplier calls each state. */
export const SUPPLIER_ORDER_LABEL: Record<OrderStatus, string> = {
  ...ORDER_LABEL,
  paid: "New order: accept or decline",
  accepted: "To ship",
  delivered: "Delivered, payout pending",
  settled: "Paid out",
};
export const ORDER_TONE: Record<OrderStatus, string> = {
  awaiting_payment: "bg-amber-50 text-amber-800 ring-amber-200",
  paid: "bg-sky-50 text-sky-800 ring-sky-200",
  accepted: "bg-sky-50 text-sky-800 ring-sky-200",
  shipped: "bg-indigo-50 text-indigo-800 ring-indigo-200",
  disputed: "bg-red-50 text-red-800 ring-red-200",
  delivered: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  settled: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  cancelled: "bg-slate-100 text-slate-600 ring-slate-200",
  refunded: "bg-slate-100 text-slate-600 ring-slate-200",
};
export const RFQ_LABEL: Record<RfqStatus, string> = { open: "Open", awarded: "Ordered", closed: "Closed", cancelled: "Cancelled" };
export const SUPPLIER_LABEL: Record<SupplierStatus, string> = {
  pending: "Waiting for approval",
  approved: "Approved",
  rejected: "Changes needed",
  suspended: "Suspended",
};
export const SUPPLIER_TONE: Record<SupplierStatus, string> = {
  pending: "bg-amber-50 text-amber-800 ring-amber-200",
  approved: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  rejected: "bg-red-50 text-red-800 ring-red-200",
  suspended: "bg-slate-100 text-slate-600 ring-slate-200",
};
export const badge = "inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset";

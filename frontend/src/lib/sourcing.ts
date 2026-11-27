// Types for /api/v1/sourcing (mirrors backend/app/sourcing/schemas.py).
// Prices and quantities arrive as exact decimal strings; never convert them to floats for maths.

export type Supplier = {
  id: string;
  scope: "organization" | "global";
  name: string;
  country_code: string | null;
  website_url: string | null;
  contact_email: string | null;
  phone: string | null;
  gstin: string | null;
  notes: string | null;
  status: "active" | "inactive";
  created_at: string;
};

export type OfferState = "current" | "scheduled" | "expired";

export type Offer = {
  id: string;
  supplier: { id: string; name: string; scope: "organization" | "global" };
  product: { id: string; model: string; manufacturer_name: string | null; category_name: string; mpn: string | null };
  region_code: string;
  currency_code: string;
  unit_price: string;
  tax_included: boolean;
  moq: string | null;
  lead_time_days: number | null;
  valid_from: string;
  valid_to: string | null;
  state: OfferState;
  availability_status: string;
  source: string;
  supplier_sku: string | null;
  notes: string | null;
  replaces_offer_id: string | null;
  replaced_by_offer_id: string | null;
  created_by: string | null;
  created_at: string;
};

export type OfferPage = { items: Offer[]; next_cursor: string | null };

export const AVAILABILITY_LABEL: Record<string, string> = {
  unknown: "Unknown",
  in_stock: "In stock",
  limited: "Limited stock",
  backorder: "On backorder",
  out_of_stock: "Out of stock",
  discontinued: "Discontinued",
};

export const STATE_LABEL: Record<OfferState, string> = {
  current: "Current",
  scheduled: "Starts later",
  expired: "Ended",
};

/** Display a decimal string with grouping, without going through floating point. */
export function formatPrice(amount: string, currency: string): string {
  const [whole, frac = ""] = amount.split(".");
  const grouped = currency === "INR" ? groupIndian(whole) : whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const decimals = frac.length === 0 ? "" : `.${frac.padEnd(2, "0")}`;
  return `${currency} ${grouped}${decimals}`;
}

/** 1234567 -> 12,34,567 (Indian digit grouping). */
function groupIndian(whole: string): string {
  if (whole.length <= 3) return whole;
  const last3 = whole.slice(-3);
  const rest = whole.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${rest},${last3}`;
}

export const shortDate = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" }) : null;

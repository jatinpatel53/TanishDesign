// Types for /api/v1/customers (mirrors backend/app/crm/schemas.py).

export type CustomerType = "residential" | "commercial" | "industrial" | "institutional" | "government";

export type Contact = {
  id: string;
  name: string;
  designation: string | null;
  email: string | null;
  phone: string | null;
  is_primary: boolean;
};

export type CustomerSummary = {
  id: string;
  name: string;
  customer_type: CustomerType;
  email: string | null;
  phone: string | null;
  city: string | null;
  region: string | null;
  status: "active" | "archived";
  primary_contact: string | null;
  created_at: string;
};

export type Customer = Omit<CustomerSummary, "primary_contact"> & {
  gstin: string | null;
  address_line1: string | null;
  address_line2: string | null;
  postal_code: string | null;
  country_code: string;
  notes: string | null;
  updated_at: string;
  contacts: Contact[];
};

export type CustomerPage = { items: CustomerSummary[]; next_cursor: string | null };

export const CUSTOMER_TYPE_LABEL: Record<CustomerType, string> = {
  residential: "Residential",
  commercial: "Commercial",
  industrial: "Industrial",
  institutional: "Institutional",
  government: "Government",
};

export const CUSTOMER_TYPE_HINT: Record<CustomerType, string> = {
  residential: "Homes and housing societies",
  commercial: "Shops, offices, hotels",
  industrial: "Factories and warehouses",
  institutional: "Schools, hospitals, trusts",
  government: "Government buildings and PSUs",
};

export const CUSTOMER_TYPE_TONE: Record<CustomerType, string> = {
  residential: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  commercial: "bg-sky-50 text-sky-700 ring-sky-600/20",
  industrial: "bg-amber-50 text-amber-800 ring-amber-600/20",
  institutional: "bg-violet-50 text-violet-700 ring-violet-600/20",
  government: "bg-slate-100 text-slate-700 ring-slate-500/20",
};

/** States and union territories of India, for the address form. */
export const INDIAN_STATES = [
  "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh",
  "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana",
  "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep",
  "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry",
  "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand",
  "West Bengal",
];

export function cityLine(c: { city: string | null; region: string | null }): string {
  return [c.city, c.region].filter(Boolean).join(", ");
}

// ---------------------------------------------------------------- sites (mirrors SiteOut)
export type RoofType = "rcc_flat" | "metal_sheet" | "tiled" | "asbestos" | "ground" | "carport" | "other";

/** Decimal values arrive as exact strings, or null when unknown. Never show an unknown as zero. */
export type Site = {
  id: string;
  customer_id: string;
  customer_name: string;
  name: string;
  address_line1: string | null;
  address_line2: string | null;
  city: string | null;
  region: string | null;
  postal_code: string | null;
  country_code: string | null;
  latitude: string | null;
  longitude: string | null;
  timezone: string | null;
  utility_name: string | null;
  grid_connection_type: "lt" | "ht" | null;
  supply_phase: "single" | "three" | null;
  sanctioned_load_kw: string | null;
  consumer_number: string | null;
  tariff_category: string | null;
  monthly_consumption_kwh: string | null;
  roof_type: RoofType | null;
  roof_area_m2: string | null;
  building_height_m: string | null;
  notes: string | null;
  status: "active" | "archived";
  created_at: string;
  updated_at: string;
};

export type SitePage = { items: Site[]; next_cursor: string | null };

export const ROOF_TYPE_LABEL: Record<RoofType, string> = {
  rcc_flat: "RCC flat roof",
  metal_sheet: "Metal sheet roof",
  tiled: "Tiled roof",
  asbestos: "Asbestos sheet roof",
  ground: "Ground mount",
  carport: "Carport",
  other: "Other",
};

export const CONNECTION_LABEL = { lt: "LT (low tension)", ht: "HT (high tension)" } as const;
export const PHASE_LABEL = { single: "Single phase", three: "Three phase" } as const;

/** Common distribution companies, offered as suggestions; any name can be typed. */
export const DISCOMS = [
  "Adani Electricity Mumbai", "APCPDCL", "APEPDCL", "APSPDCL", "BESCOM", "BEST", "BSES Rajdhani", "BSES Yamuna",
  "CESC", "CESCOM", "DGVCL", "GESCOM", "HESCOM", "JVVNL", "AVVNL", "JdVVNL", "KSEB", "MESCOM", "MGVCL",
  "MPCZ", "MPEZ", "MPWZ", "MSEDCL", "PGVCL", "PSPCL", "Tata Power Delhi", "Tata Power Mumbai", "TANGEDCO",
  "TGSPDCL", "TGNPDCL", "Torrent Power", "UGVCL", "UHBVN", "DHBVN", "UPPCL", "WBSEDCL",
];

/** Group digits of a decimal string for display without converting it to a float. */
export function fmtDecimal(v: string | null, unit?: string): string | null {
  if (v === null) return null;
  const [int, frac] = v.split(".");
  const neg = int.startsWith("-");
  const digits = neg ? int.slice(1) : int;
  const grouped = digits.length > 3
    ? digits.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + digits.slice(-3)
    : digits;
  const text = (neg ? "-" : "") + grouped + (frac ? "." + frac : "");
  return unit ? `${text} ${unit}` : text;
}

export function mapsUrl(lat: string, lng: string): string {
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${lat},${lng}`)}`;
}

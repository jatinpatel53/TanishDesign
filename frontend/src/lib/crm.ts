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

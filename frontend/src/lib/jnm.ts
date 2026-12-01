// JNM stock: shared with the companies the platform owner allows.

export type JnmStatus = { available: boolean; is_source: boolean };

export type JnmItem = {
  id: string;
  product_id: string;
  sku: string;
  name: string;
  manufacturer: string | null;
  model: string | null;
  unit_code: string;
  on_hand: string;
  unit_price: string | null;
  currency_code: string;
};

export type JnmCompany = {
  organization_id: string;
  name: string;
  status: string;
  is_source: boolean;
  granted: boolean;
  granted_at: string | null;
  granted_by_name: string | null;
  note: string | null;
};

export type JnmHistory = {
  organization_name: string;
  granted_at: string;
  granted_by_name: string | null;
  revoked_at: string | null;
  revoked_by_name: string | null;
  note: string | null;
};

export type PlatformJnm = {
  source_organization_id: string | null;
  source_name: string | null;
  shared_items: number;
  priced_items: number;
  companies: JnmCompany[];
  history: JnmHistory[];
};

export const inr = (v: string | number) =>
  Number(v).toLocaleString("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });

export const qty = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

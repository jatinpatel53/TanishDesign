// Types for BOM, document and branding APIs (mirror backend/app/boms and app/documents).

export type Issue = { code: string; message: string; line_id: string | null; blocking: boolean };

export type LinePrice = {
  source_type: string;
  reference: string | null;
  currency_code: string;
  unit_price: string;
  tax_included: boolean;
  fx_rate: string | null;
  unit_net: string;
  net: string;
  tax: string;
  gross: string;
  valid_to: string | null;
  captured_at: string | null;
};

export type BomLine = {
  id: string;
  position: number;
  product_id: string;
  spec_version_id: string;
  spec_version_number: number;
  spec_version_status: string;
  category_code: string;
  description: string;
  quantity: string;
  unit_code: string;
  hsn_code: string | null;
  origin: "derived" | "manual";
  provenance: Record<string, unknown>;
  price_source: "supplier_offer" | "manual" | "tsd_inventory" | null;
  supplier_offer_id: string | null;
  tsd_item_id: string | null;
  manual_unit_price: string | null;
  manual_currency_code: string | null;
  manual_price_reference: string | null;
  tax_rate_percent: string | null;
  fx_rate: string | null;
  fx_source: string | null;
  notes: string | null;
  quoted: { currency_code: string; unit_price: string; tax_included: boolean; reference: string | null } | null;
  price: LinePrice | null;
};

export type Totals = { currency_code: string; net: string; tax: string; gross: string; priced_lines: number; lines: number; tax_by_rate: Record<string, string> };

export type Bom = {
  id: string;
  project_id: string;
  revision_number: number;
  bom_number: number;
  status: "draft" | "released" | "superseded";
  editable: boolean;
  currency_code: string;
  region_code: string | null;
  notes: string | null;
  lock_version: number;
  calculation_run_id: string | null;
  supersedes_bom_id: string | null;
  created_by_name: string | null;
  released_by_name: string | null;
  created_at: string;
  released_at: string | null;
  lines: BomLine[];
  totals: Totals;
  issues: Issue[];
};

export type BomSummary = { id: string; revision_number: number; bom_number: number; status: Bom["status"]; currency_code: string; lines: number; gross: string | null; created_at: string; released_at: string | null };

export type OfferOption = {
  kind: "supplier_offer" | "tsd_inventory";
  id: string;
  supplier_name: string;
  region_code: string;
  currency_code: string;
  unit_price: string;
  tax_included: boolean;
  moq: string | null;
  lead_time_days: number | null;
  availability_status: string;
  valid_from: string;
  valid_to: string | null;
  source: string;
  created_at: string;
  current: boolean;
  on_hand: string | null;
};

export type DocKind = "proposal_pdf" | "bom_pdf" | "bom_xlsx";
export type DocumentRow = {
  id: string;
  kind: DocKind;
  status: "pending" | "ready" | "failed";
  filename: string;
  content_type: string;
  size_bytes: number | null;
  sha256: string | null;
  error: string | null;
  revision_number: number;
  bom_id: string;
  bom_number: number;
  created_by_name: string | null;
  created_at: string;
  completed_at: string | null;
};

export const DOC_LABEL: Record<DocKind, string> = { proposal_pdf: "Customer proposal (PDF)", bom_pdf: "Bill of materials (PDF)", bom_xlsx: "Bill of materials (Excel)" };

export type Branding = {
  display_name: string | null;
  primary_color: string | null;
  accent_color: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  address: string | null;
  logo_file_id: string | null;
  logo_url: string | null;
  updated_at: string | null;
};

export const CATEGORY_LABEL: Record<string, string> = {
  pv_module: "PV module",
  string_inverter: "String inverter",
  hybrid_inverter: "Hybrid inverter",
  microinverter: "Microinverter",
  battery: "Battery",
};

export const category = (c: string) => CATEGORY_LABEL[c] ?? c.replaceAll("_", " ").replace(/^./, (x) => x.toUpperCase());

/** Indian digit grouping, two decimals. */
export function money(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "–";
  const n = Number(v);
  return Number.isFinite(n) ? n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "–";
}

export const qty = (v: string) => String(Number(v));

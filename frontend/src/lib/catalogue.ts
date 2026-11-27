// Types for /api/v1/catalogue (mirrors backend/app/catalogue/schemas.py).

export type SpecField = {
  key: string;
  label: string;
  type: "number" | "integer" | "text" | "enum" | "boolean";
  unit: string | null;
  min: number | null;
  max: number | null;
  required: boolean;
  choices: string[];
};

export type Category = { code: string; name: string; fields: SpecField[] };

export type Manufacturer = {
  id: string;
  name: string;
  website_url: string | null;
  country_code: string | null;
  scope: "organization" | "global";
};

export type VersionSummary = { id: string; version_number: number; status: VersionStatus };
export type VersionStatus = "draft" | "in_review" | "approved" | "retired";

export type Version = {
  id: string;
  version_number: number;
  status: VersionStatus;
  specification: Record<string, string | number | boolean>;
  missing_required: string[];
  source_reference: string | null;
  datasheet_file_id: string | null;
  effective_from: string | null;
  effective_to: string | null;
  created_by: string | null;
  last_edited_by: string | null;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  review_note: string | null;
  created_at: string;
};

export type Product = {
  id: string;
  scope: "organization" | "global";
  category_code: string;
  category_name: string;
  manufacturer: Manufacturer | null;
  model: string;
  mpn: string | null;
  sku: string | null;
  gtin: string | null;
  hsn_code: string | null;
  country_of_origin: string | null;
  lifecycle_status: string;
  current_version: VersionSummary | null;
  open_version: VersionSummary | null;
  created_at: string;
};

export type ProductDetail = Product & { versions: Version[] };
export type ProductPage = { items: Product[]; next_cursor: string | null };
export type ReviewItem = { product: Product; version: Version };

export const STATUS_LABEL: Record<VersionStatus, string> = {
  draft: "Draft",
  in_review: "Waiting for review",
  approved: "Approved",
  retired: "Replaced",
};

export const STATUS_STYLE: Record<VersionStatus, string> = {
  draft: "bg-slate-100 text-slate-700",
  in_review: "bg-amber-100 text-amber-800",
  approved: "bg-emerald-100 text-emerald-800",
  retired: "bg-slate-100 text-slate-500",
};

export const LIFECYCLE_LABEL: Record<string, string> = {
  draft: "Not yet approved",
  active: "Active",
  discontinued: "Discontinued",
  retired: "Retired",
};

/** Human-readable value for a stored specification value. */
export function formatSpecValue(field: SpecField | undefined, value: unknown): string {
  if (value === undefined || value === null) return "Unknown";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  const unit = field?.unit ? ` ${field.unit}` : "";
  if (field?.type === "enum") return String(value).replaceAll("_", " ");
  return `${String(value)}${unit}`;
}

export const productTitle = (p: Product) => [p.manufacturer?.name, p.model].filter(Boolean).join(" ");

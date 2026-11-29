export type ImportStatus = "previewed" | "failed" | "published" | "cancelled" | "expired";
export type RowStatus = "valid" | "error" | "duplicate" | "created";

export type ImportJob = {
  id: string;
  kind: string;
  status: ImportStatus;
  filename: string;
  file_sha256: string | null;
  importer_version: string;
  columns: string[];
  total_rows: number;
  valid_rows: number;
  error_rows: number;
  duplicate_rows: number;
  created_rows: number;
  error: string | null;
  created_at: string;
  published_at: string | null;
};

export type ImportPage = { items: ImportJob[]; next_cursor: string | null };

export type ImportRow = {
  row_number: number;
  status: RowStatus;
  raw: Record<string, string>;
  errors: string[];
  new_manufacturer: boolean;
  spec_fields: number;
  duplicate_of_product_id: string | null;
  duplicate_of_row: number | null;
  product_id: string | null;
};

export type ImportRowPage = { items: ImportRow[]; next_after: number | null };

export const IMPORT_STATUS_LABEL: Record<ImportStatus, string> = {
  previewed: "Ready to review",
  failed: "Could not read file",
  published: "Imported",
  cancelled: "Cancelled",
  expired: "Expired",
};

export const IMPORT_STATUS_STYLE: Record<ImportStatus, string> = {
  previewed: "bg-amber-100 text-amber-900",
  failed: "bg-red-100 text-red-800",
  published: "bg-emerald-100 text-emerald-800",
  cancelled: "bg-slate-100 text-slate-700",
  expired: "bg-slate-100 text-slate-700",
};

export const ROW_STATUS_LABEL: Record<RowStatus, string> = {
  valid: "Ready",
  error: "Needs fixing",
  duplicate: "Already exists",
  created: "Created",
};

export const ROW_STATUS_STYLE: Record<RowStatus, string> = {
  valid: "bg-sky-100 text-sky-800",
  error: "bg-red-100 text-red-800",
  duplicate: "bg-slate-100 text-slate-700",
  created: "bg-emerald-100 text-emerald-800",
};

const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

/** Browsers report CSV files differently (Windows often says application/vnd.ms-excel),
 * so the type sent for an import is chosen from the file name. Null = not supported. */
export function importContentType(name: string): string | null {
  const lower = name.toLowerCase();
  if (lower.endsWith(".csv")) return "text/csv";
  if (lower.endsWith(".xlsx")) return XLSX;
  return null;
}

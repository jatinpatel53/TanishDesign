import { IMPORT_STATUS_LABEL, IMPORT_STATUS_STYLE, ROW_STATUS_LABEL, ROW_STATUS_STYLE, type ImportStatus, type RowStatus } from "@/lib/imports";

export function ImportStatusBadge({ status }: { status: ImportStatus }) {
  return <span className={`inline-block rounded px-1.5 py-0.5 text-xs font-medium ${IMPORT_STATUS_STYLE[status]}`}>{IMPORT_STATUS_LABEL[status]}</span>;
}

export function RowStatusBadge({ status }: { status: RowStatus }) {
  return <span className={`inline-block rounded px-1.5 py-0.5 text-xs font-medium ${ROW_STATUS_STYLE[status]}`}>{ROW_STATUS_LABEL[status]}</span>;
}

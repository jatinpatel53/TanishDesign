import { STATUS_LABEL, STATUS_STYLE, type VersionStatus } from "@/lib/catalogue";

export default function StatusBadge({ status, prefix }: { status: VersionStatus; prefix?: string }) {
  return (
    <span className={`inline-block rounded px-1.5 py-0.5 text-xs font-medium ${STATUS_STYLE[status]}`}>
      {prefix ? `${prefix} ` : ""}
      {STATUS_LABEL[status]}
    </span>
  );
}

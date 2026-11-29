import { REVISION_LABEL, REVISION_TONE, type RevisionStatus, STATUS_LABEL, STATUS_TONE, type ProjectStatus } from "@/lib/projects";

const base = "inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset";

export default function ProjectStatusBadge({ status }: { status: ProjectStatus }) {
  return <span className={`${base} ${STATUS_TONE[status]}`}>{STATUS_LABEL[status]}</span>;
}

export function RevisionBadge({ status }: { status: RevisionStatus }) {
  return <span className={`${base} ${REVISION_TONE[status]}`}>{REVISION_LABEL[status]}</span>;
}

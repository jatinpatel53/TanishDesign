import { DUE_TONE, PRIORITY_LABEL, PRIORITY_TONE, STAGE_LABEL, STAGE_TONE, type Due, type Priority, type Stage, when } from "@/lib/leads";

const base = "inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset";

export function StageBadge({ stage }: { stage: Stage }) {
  return <span className={`${base} ${STAGE_TONE[stage]}`}>{STAGE_LABEL[stage]}</span>;
}

export function PriorityBadge({ priority }: { priority: Priority }) {
  return <span className={`${base} ${PRIORITY_TONE[priority]}`}>{PRIORITY_LABEL[priority]}</span>;
}

/** When the next follow-up is, coloured red when overdue and amber when due today. */
export function FollowUp({ iso, due }: { iso: string | null; due: Due }) {
  if (!iso || !due) return <span className="text-slate-400">Not planned</span>;
  return (
    <span className={`font-medium ${DUE_TONE[due]}`}>
      {due === "overdue" ? "Overdue · " : due === "today" ? "Today · " : ""}
      {when(iso)}
    </span>
  );
}

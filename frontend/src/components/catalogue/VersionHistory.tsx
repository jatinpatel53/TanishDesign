import StatusBadge from "@/components/catalogue/StatusBadge";
import type { Version } from "@/lib/catalogue";

const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" }) : null);

type Props = { versions: Version[]; names: Record<string, string> };

export default function VersionHistory({ versions, names }: Props) {
  const who = (id: string | null) => (id ? names[id] ?? "a former member" : "unknown");
  return (
    <section className="mt-10">
      <h2 className="text-lg font-semibold">Version history</h2>
      <ol className="mt-3 divide-y divide-slate-200 rounded-lg border border-slate-200">
        {versions.map((v) => (
          <li key={v.id} className="px-4 py-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">Version {v.version_number}</span>
              <StatusBadge status={v.status} />
            </div>
            <p className="mt-1 text-slate-600">
              Started by {who(v.created_by)} on {day(v.created_at)}
              {v.submitted_at && <>. Sent for review by {who(v.submitted_by)} on {day(v.submitted_at)}</>}
              {v.approved_at && <>. Approved by {who(v.approved_by)} on {day(v.approved_at)}</>}
              {v.effective_to && <>. Replaced on {day(v.effective_to)}</>}.
            </p>
            {v.review_note && <p className="mt-1 text-slate-500">Reviewer note: {v.review_note}</p>}
          </li>
        ))}
      </ol>
    </section>
  );
}

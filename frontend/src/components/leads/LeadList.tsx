"use client";

import Link from "next/link";
import { useState } from "react";

import { FollowUp, PriorityBadge, StageBadge } from "@/components/leads/LeadBadges";
import EmptyState from "@/components/ui/EmptyState";
import Icon from "@/components/ui/Icon";
import { apiGet, describeError } from "@/lib/client";
import { fmtDecimal } from "@/lib/crm";
import { dueState, type LeadPage, rupees, SOURCE_LABEL } from "@/lib/leads";

type Props = { initial: LeadPage; query: string; filtered: boolean; canEdit: boolean };

export default function LeadList({ initial, query, filtered, canEdit }: Props) {
  const [items, setItems] = useState(initial.items);
  const [next, setNext] = useState(initial.next_offset);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [now] = useState(() => Date.now());

  async function more() {
    if (next === null) return;
    setBusy(true);
    setError(null);
    const params = new URLSearchParams(query);
    params.set("offset", String(next));
    const res = await apiGet<LeadPage>(`/leads?${params}`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setItems((prev) => [...prev, ...res.data.items]);
    setNext(res.data.next_offset);
  }

  if (items.length === 0) {
    return (
      <div className="mt-6">
        <EmptyState
          icon="funnel"
          title={filtered ? "No matching leads" : "No leads yet"}
          action={
            !filtered && canEdit ? (
              <Link href="/app/leads/new" className="btn btn-primary">
                <Icon name="plus" className="h-4 w-4" />
                Add your first lead
              </Link>
            ) : undefined
          }
        >
          {filtered
            ? "Try another name, phone number or filter."
            : "Every enquiry from calls, walk-ins, referrals, ads or your website form, followed up until it is won."}
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="mt-6">
      <p className="mb-2 text-sm text-slate-500">{initial.total === 1 ? "1 lead" : `${initial.total} leads`}</p>
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">Lead</th>
              <th scope="col">Contact</th>
              <th scope="col">Need</th>
              <th scope="col">Stage</th>
              <th scope="col">Owner</th>
              <th scope="col">Next follow-up</th>
            </tr>
          </thead>
          <tbody>
            {items.map((l) => (
              <tr key={l.id}>
                <td>
                  <Link href={`/app/leads/${l.id}`} className="link font-medium">{l.name}</Link>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                    <span className="font-mono">{l.code}</span>
                    {l.company && <span>· {l.company}</span>}
                    {l.city && <span>· {l.city}</span>}
                  </div>
                </td>
                <td className="text-slate-600">
                  {l.phone && <div>{l.phone}</div>}
                  {l.email && <div className="max-w-[14rem] truncate">{l.email}</div>}
                  <div className="text-xs text-slate-400">{SOURCE_LABEL[l.source]}</div>
                </td>
                <td className="text-slate-600">
                  {l.capacity_kwp && <div className="tabular-nums">{fmtDecimal(l.capacity_kwp)} kWp</div>}
                  {l.estimated_value && <div className="tabular-nums">{rupees(l.estimated_value)}</div>}
                  {!l.capacity_kwp && !l.estimated_value && <span className="text-slate-400">—</span>}
                </td>
                <td>
                  <div className="flex flex-col items-start gap-1">
                    <StageBadge stage={l.stage} />
                    <PriorityBadge priority={l.priority} />
                  </div>
                </td>
                <td className="text-slate-600">{l.assigned_to?.name ?? <span className="text-amber-700">Unassigned</span>}</td>
                <td className="text-sm">
                  {l.stage === "won" || l.stage === "lost" ? <span className="text-slate-400">Closed</span> : <FollowUp iso={l.next_follow_up_at} due={dueState(l.next_follow_up_at, now)} />}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {error && <p role="alert" className="alert-error mt-3">{error}</p>}
      {next !== null && (
        <button type="button" onClick={more} disabled={busy} className="btn btn-secondary mt-4">
          {busy ? "Loading…" : "Show more"}
        </button>
      )}
    </div>
  );
}

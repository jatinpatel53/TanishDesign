"use client";

import Link from "next/link";
import { useState } from "react";

import { PriorityBadge } from "@/components/leads/LeadBadges";
import { apiPost, describeError } from "@/lib/client";
import { fmtDecimal } from "@/lib/crm";
import { type Board, dueState, DUE_TONE, type Lead, type LeadSummary, OPEN_STAGES, rupees, type Stage, STAGE_LABEL, when } from "@/lib/leads";

/** The open pipeline as columns. Drag a card to another column, or use its menu, to move it.
 *  Winning and losing happen on the lead's page, where the reason and conversion are asked for. */
export default function LeadBoard({ initial, canEdit }: { initial: Board; canEdit: boolean }) {
  const [cols, setCols] = useState(initial.columns);
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<Stage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [now] = useState(() => Date.now());

  async function move(lead: LeadSummary, to: Stage) {
    if (lead.stage === to) return;
    const before = cols;
    // Move at once; put it back if the server refuses.
    setCols((all) =>
      all.map((c) => {
        if (c.stage === lead.stage) return { ...c, count: c.count - 1, items: c.items.filter((x) => x.id !== lead.id) };
        if (c.stage === to) return { ...c, count: c.count + 1, items: [{ ...lead, stage: to }, ...c.items] };
        return c;
      }),
    );
    setError(null);
    const res = await apiPost<Lead>(`/leads/${lead.id}/stage`, { stage: to });
    if (!res.ok) {
      setCols(before);
      setError(describeError(res.error));
    }
  }

  return (
    <div className="mt-6">
      {error && <p role="alert" className="alert-error mb-3">{error}</p>}
      <div className="flex gap-4 overflow-x-auto pb-4">
        {cols.map((c) => (
          <section
            key={c.stage}
            aria-label={STAGE_LABEL[c.stage]}
            className={`flex w-72 shrink-0 flex-col rounded-xl border bg-slate-100/70 ${over === c.stage ? "border-brand ring-2 ring-brand/30" : "border-slate-200"}`}
            onDragOver={(e) => {
              if (!canEdit || !dragging) return;
              e.preventDefault();
              setOver(c.stage);
            }}
            onDragLeave={() => setOver(null)}
            onDrop={(e) => {
              e.preventDefault();
              setOver(null);
              const id = e.dataTransfer.getData("text/plain");
              const lead = cols.flatMap((x) => x.items).find((x) => x.id === id);
              if (lead) void move(lead, c.stage);
            }}
          >
            <header className="flex items-baseline justify-between px-3 pb-2 pt-3">
              <h2 className="text-sm font-semibold text-slate-800">
                {STAGE_LABEL[c.stage]} <span className="font-normal text-slate-500">({c.count})</span>
              </h2>
              {Number(c.value) > 0 && <span className="text-xs tabular-nums text-slate-500">{rupees(c.value)}</span>}
            </header>
            <ul className="flex min-h-24 flex-col gap-2 px-2 pb-3">
              {c.items.map((l) => {
                const due = dueState(l.next_follow_up_at, now);
                return (
                  <li
                    key={l.id}
                    draggable={canEdit}
                    onDragStart={(e) => {
                      e.dataTransfer.setData("text/plain", l.id);
                      setDragging(l.id);
                    }}
                    onDragEnd={() => setDragging(null)}
                    className={`rounded-lg border border-slate-200 bg-white p-3 text-sm shadow-sm ${canEdit ? "cursor-grab active:cursor-grabbing" : ""} ${dragging === l.id ? "opacity-50" : ""}`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <Link href={`/app/leads/${l.id}`} className="link min-w-0 font-medium">
                        <span className="block truncate">{l.name}</span>
                      </Link>
                      <PriorityBadge priority={l.priority} />
                    </div>
                    <p className="mt-0.5 truncate text-xs text-slate-500">
                      {[l.code, l.company, l.city].filter(Boolean).join(" · ")}
                    </p>
                    {(l.capacity_kwp || l.estimated_value) && (
                      <p className="mt-1 text-xs tabular-nums text-slate-700">
                        {[l.capacity_kwp && `${fmtDecimal(l.capacity_kwp)} kWp`, l.estimated_value && rupees(l.estimated_value)].filter(Boolean).join(" · ")}
                      </p>
                    )}
                    <div className="mt-2 flex items-center justify-between gap-2 text-xs">
                      <span className={due ? `font-medium ${DUE_TONE[due]}` : "text-slate-400"}>
                        {due ? `${due === "overdue" ? "Overdue" : due === "today" ? "Today" : "Next"}: ${when(l.next_follow_up_at)}` : "No follow-up"}
                      </span>
                      <span className="truncate text-slate-500">{l.assigned_to?.name.split(" ")[0] ?? "—"}</span>
                    </div>
                    {canEdit && (
                      <label className="mt-2 block">
                        <span className="sr-only">Move {l.name} to</span>
                        <select
                          value={l.stage}
                          onChange={(e) => void move(l, e.target.value as Stage)}
                          className="w-full rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-600"
                        >
                          {OPEN_STAGES.map((s) => (
                            <option key={s} value={s}>{s === l.stage ? `In ${STAGE_LABEL[s]}` : `Move to ${STAGE_LABEL[s]}`}</option>
                          ))}
                        </select>
                      </label>
                    )}
                  </li>
                );
              })}
              {c.count > c.items.length && (
                <li className="px-1 text-xs text-slate-500">
                  {c.count - c.items.length} more in the list view.
                </li>
              )}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}

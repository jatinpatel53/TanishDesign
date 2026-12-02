"use client";

import { useState } from "react";

import Icon from "@/components/ui/Icon";
import { type ApiError, apiGet } from "@/lib/client";
import { type ActivityItem, type ActivityPage, when } from "@/lib/platform";

type Props = { initial: ActivityPage | null; report: (msg: string | null, e: ApiError | null) => void };

const FILTERS: [string, string][] = [
  ["", "Everything"],
  ["platform.", "Platform owner actions"],
  ["billing.", "Billing"],
  ["auth.", "Sign-ins"],
  ["user.", "New accounts"],
  ["member.", "Team changes"],
  ["organization.", "Companies"],
];

function details(e: ActivityItem): string {
  const parts = Object.entries(e.metadata)
    .filter(([, v]) => v !== null && v !== "" && typeof v !== "object")
    .map(([k, v]) => `${k.replaceAll("_", " ")}: ${String(v)}`);
  return parts.join(" · ");
}

export default function ActivityPanel({ initial, report }: Props) {
  const [items, setItems] = useState(initial?.items ?? []);
  const [cursor, setCursor] = useState(initial?.next_cursor ?? null);
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);

  async function load(action: string, after: string | null) {
    setBusy(true);
    const p = new URLSearchParams({ limit: "50" });
    if (action) p.set("action", action);
    if (after) p.set("cursor", after);
    const res = await apiGet<ActivityPage>(`/platform/activity?${p}`);
    setBusy(false);
    if (!res.ok) return report(null, res.error);
    setItems((prev) => (after ? [...prev, ...res.data.items] : res.data.items));
    setCursor(res.data.next_cursor);
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="Filter activity"
          className="input mt-0 w-56"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
            void load(e.target.value, null);
          }}
        >
          {FILTERS.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
        <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => load(filter, null)}>
          Refresh
        </button>
      </div>
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>When</th>
              <th>What</th>
              <th>Who</th>
              <th>Company</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 && (
              <tr>
                <td colSpan={4} className="text-slate-500">
                  No activity yet.
                </td>
              </tr>
            )}
            {items.map((e) => (
              <tr key={e.id}>
                <td className="whitespace-nowrap text-sm">{when(e.created_at)}</td>
                <td>
                  <span className="font-mono text-xs text-slate-800">{e.action}</span>
                  {e.acting_as_platform && (
                    <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-brand-soft px-2 py-0.5 text-xs font-semibold text-brand-dark">
                      <Icon name="shield" className="h-3 w-3" /> Platform
                    </span>
                  )}
                  {details(e) && <span className="block text-xs text-slate-500">{details(e)}</span>}
                </td>
                <td className="text-sm">{e.actor ? e.actor.email : <span className="text-slate-400">System</span>}</td>
                <td className="text-sm">{e.organization_name ?? <span className="text-slate-400">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {cursor && (
        <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => load(filter, cursor)}>
          Load older
        </button>
      )}
    </div>
  );
}

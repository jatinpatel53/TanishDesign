"use client";

import Link from "next/link";
import { useState } from "react";

import ProjectStatusBadge from "@/components/projects/ProjectStatusBadge";
import EmptyState from "@/components/ui/EmptyState";
import { apiGet, describeError } from "@/lib/client";
import { fmtDecimal } from "@/lib/crm";
import { fmtDate, type ProjectPage, SYSTEM_TYPE_LABEL } from "@/lib/projects";

type Props = { initial: ProjectPage; query: string; filtered: boolean; canAdd: boolean };

export default function ProjectList({ initial, query, filtered, canAdd }: Props) {
  const [items, setItems] = useState(initial.items);
  const [cursor, setCursor] = useState(initial.next_cursor);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function more() {
    if (!cursor) return;
    setBusy(true);
    setError(null);
    const params = new URLSearchParams(query);
    params.set("cursor", cursor);
    const res = await apiGet<ProjectPage>(`/projects?${params}`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setItems((prev) => [...prev, ...res.data.items]);
    setCursor(res.data.next_cursor);
  }

  if (items.length === 0) {
    return (
      <div className="mt-6">
        <EmptyState
          icon="sun"
          title={filtered ? "No matching projects" : "No projects yet"}
          action={!filtered && canAdd ? <Link href="/app/projects/new" className="btn btn-primary">Start your first project</Link> : undefined}
        >
          {filtered
            ? "Try another name, customer, city or project number, or show all statuses."
            : "A project is a solar proposal for one customer site. Start one to get a first generation and savings estimate in a minute."}
        </EmptyState>
      </div>
    );
  }
  return (
    <div className="mt-6">
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Project</th>
              <th>Customer and site</th>
              <th>System</th>
              <th className="text-right">Capacity</th>
              <th>Status</th>
              <th>Updated</th>
            </tr>
          </thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.id} className="hover:bg-slate-50">
                <td>
                  <Link href={`/app/projects/${p.id}`} className="font-medium text-slate-900 hover:text-brand">
                    {p.name}
                  </Link>
                  <div className="font-mono text-xs text-slate-500">{p.code}</div>
                </td>
                <td>
                  <Link href={`/app/customers/${p.customer_id}`} className="text-slate-800 hover:text-brand">{p.customer_name}</Link>
                  <div className="text-xs text-slate-500">
                    <Link href={`/app/sites/${p.site_id}`} className="hover:text-brand">{p.site_name}</Link>
                    {p.site_city && `, ${p.site_city}`}
                  </div>
                </td>
                <td className="whitespace-nowrap text-sm text-slate-600">{SYSTEM_TYPE_LABEL[p.system_type]}</td>
                <td className="whitespace-nowrap text-right tabular-nums">{p.capacity_kwp ? `${fmtDecimal(p.capacity_kwp)} kWp` : <span className="text-slate-400">Not set</span>}</td>
                <td><ProjectStatusBadge status={p.status} /></td>
                <td className="whitespace-nowrap text-sm text-slate-500">{fmtDate(p.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {error && <p role="alert" className="alert-error mt-3">{error}</p>}
      {cursor && (
        <button type="button" onClick={more} disabled={busy} className="btn btn-secondary mt-4">
          {busy ? "Loading…" : "Show more"}
        </button>
      )}
    </div>
  );
}

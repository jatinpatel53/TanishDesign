"use client";

import { useState } from "react";

import type { AuditEvent, AuditPage } from "@/lib/api";
import { apiGet, describeError } from "@/lib/client";
import { ROLE_LABEL } from "@/lib/roles";

const role = (r: unknown) => ROLE_LABEL[String(r)] ?? String(r);

/** Plain-language sentence for each recorded action. */
function describe(e: AuditEvent): string {
  const m = e.metadata;
  switch (e.action) {
    case "user.registered":
      return "Created an account";
    case "organization.created":
      return `Created the organization ${String(m.name ?? "")}`.trim();
    case "auth.login":
      return "Signed in";
    case "auth.logout":
      return "Signed out";
    case "auth.organization_switched":
      return "Switched to this organization";
    case "member.role_changed":
      return `Changed a member's role from ${role(m.from)} to ${role(m.to)}`;
    case "member.removed":
      return `Removed a member (${role(m.role)})`;
    case "member.joined":
      return `Joined as ${role(m.role)}`;
    case "invitation.created":
      return `Invited ${String(m.email)} as ${role(m.role)}`;
    case "invitation.revoked":
      return `Cancelled the invitation for ${String(m.email)}`;
    case "invitation.accepted":
      return "Accepted an invitation";
    default:
      return e.action;
  }
}

const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export default function AuditLog({ initial }: { initial: AuditPage }) {
  const [items, setItems] = useState(initial.items);
  const [cursor, setCursor] = useState(initial.next_cursor);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function more() {
    if (!cursor) return;
    setBusy(true);
    setError(null);
    const res = await apiGet<AuditPage>(`/organization/audit-events?cursor=${encodeURIComponent(cursor)}`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setItems((prev) => [...prev, ...res.data.items]);
    setCursor(res.data.next_cursor);
  }

  if (items.length === 0) return <p className="mt-6 text-slate-600">Nothing has been recorded yet.</p>;

  return (
    <div className="mt-6">
      <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200">
        {items.map((e) => (
          <li key={e.id} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-3">
            <div>
              <p>{describe(e)}</p>
              <p className="text-sm text-slate-500">{e.actor ? `${e.actor.full_name} (${e.actor.email})` : "System"}</p>
            </div>
            <time dateTime={e.created_at} className="text-sm text-slate-500" title={e.request_id ?? undefined}>
              {when(e.created_at)}
            </time>
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      {cursor && (
        <button
          type="button"
          onClick={more}
          disabled={busy}
          className="mt-4 rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"
        >
          {busy ? "Loading…" : "Show older"}
        </button>
      )}
    </div>
  );
}

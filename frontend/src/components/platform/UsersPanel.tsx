"use client";

import { useState } from "react";

import ReasonForm from "@/components/platform/ReasonForm";
import Icon from "@/components/ui/Icon";
import { type ApiError, apiGet, apiPatch, apiPost } from "@/lib/client";
import { type PlatformUser, STATUS_BADGE, type UserStatus, when } from "@/lib/platform";
import { ROLE_LABEL } from "@/lib/roles";

type Props = { initial: PlatformUser[]; report: (msg: string | null, e: ApiError | null) => void };
type Pending = { id: string; to: "active" | "disabled" } | null;

export default function UsersPanel({ initial, report }: Props) {
  const [users, setUsers] = useState(initial);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<"" | UserStatus>("");
  const [pending, setPending] = useState<Pending>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function search(e?: React.FormEvent) {
    e?.preventDefault();
    const p = new URLSearchParams();
    if (q.trim()) p.set("q", q.trim());
    if (status) p.set("status", status);
    const res = await apiGet<PlatformUser[]>(`/platform/users${p.size ? `?${p}` : ""}`);
    if (res.ok) setUsers(res.data);
    else report(null, res.error);
  }

  const replace = (u: PlatformUser) => setUsers((all) => all.map((x) => (x.id === u.id ? u : x)));

  async function changeStatus(u: PlatformUser, to: "active" | "disabled", reason: string) {
    const res = await apiPatch<PlatformUser>(`/platform/users/${u.id}/status`, { status: to, reason });
    if (res.ok) {
      replace(res.data);
      setPending(null);
      report(to === "disabled" ? `${u.email} is disabled and has been signed out everywhere.` : `${u.email} can sign in again.`, null);
    } else report(null, res.error);
  }

  async function signOut(u: PlatformUser) {
    if (!window.confirm(`Sign ${u.email} out of every browser? They can sign in again with their password.`)) return;
    setBusy(u.id);
    const res = await apiPost<{ sessions_ended: number }>(`/platform/users/${u.id}/sign-out`);
    setBusy(null);
    if (res.ok) report(`${u.email} was signed out (${res.data.sessions_ended} ${res.data.sessions_ended === 1 ? "session" : "sessions"} ended).`, null);
    else report(null, res.error);
  }

  return (
    <div className="space-y-4">
      <form onSubmit={search} className="flex flex-wrap gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or email" aria-label="Search users" className="input mt-0 max-w-sm" />
        <select value={status} onChange={(e) => setStatus(e.target.value as "" | UserStatus)} aria-label="Status" className="input mt-0 w-40">
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="disabled">Disabled</option>
          <option value="invited">Invited</option>
        </select>
        <button type="submit" className="btn btn-secondary">
          <Icon name="search" className="h-4 w-4" />
          Search
        </button>
      </form>

      {users.length === 0 && <p className="text-sm text-slate-500">No users found.</p>}
      <div className="space-y-3">
        {users.map((u) => (
          <div key={u.id} className="card card-body">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="font-semibold text-slate-900">
                  {u.full_name}
                  {u.platform_owner && <span className="ml-2 rounded-full bg-brand-soft px-2 py-0.5 text-xs font-semibold text-brand-dark">Platform owner</span>}
                </p>
                <p className="text-sm text-slate-600">{u.email}</p>
                <p className="mt-1 text-xs text-slate-500">
                  Joined {when(u.created_at)} · Last seen {when(u.last_seen_at)}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span className={`rounded-full px-2 py-0.5 text-xs font-semibold capitalize ring-1 ring-inset ${STATUS_BADGE[u.status] ?? ""}`}>{u.status}</span>
                {!u.platform_owner && (
                  <>
                    <button type="button" className="btn btn-secondary btn-sm" disabled={busy === u.id} onClick={() => signOut(u)}>
                      <Icon name="logout" className="h-4 w-4" />
                      Sign out everywhere
                    </button>
                    {u.status === "active" && (
                      <button type="button" className="btn btn-danger btn-sm" onClick={() => setPending({ id: u.id, to: "disabled" })}>
                        Disable
                      </button>
                    )}
                    {u.status === "disabled" && (
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => setPending({ id: u.id, to: "active" })}>
                        Enable
                      </button>
                    )}
                  </>
                )}
              </div>
            </div>
            {u.companies.length > 0 && (
              <p className="mt-2 text-sm text-slate-600">
                {u.companies.map((c) => `${c.organization_name} (${ROLE_LABEL[c.role] ?? c.role})`).join(" · ")}
              </p>
            )}
            {pending?.id === u.id && (
              <ReasonForm
                label={pending.to === "disabled" ? "Why disable this account? (kept in the activity log)" : "Why enable this account again?"}
                button={pending.to === "disabled" ? "Disable account" : "Enable account"}
                danger={pending.to === "disabled"}
                placeholder={pending.to === "disabled" ? "Left the company" : "Issue resolved"}
                onSubmit={(reason) => changeStatus(u, pending.to, reason)}
                onCancel={() => setPending(null)}
              />
            )}
          </div>
        ))}
      </div>
      {users.length === 200 && <p className="text-xs text-slate-500">Showing the newest 200. Search to narrow the list.</p>}
    </div>
  );
}

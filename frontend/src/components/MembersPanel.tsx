"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { Invitation, Member } from "@/lib/api";
import { apiCall, apiPost, describeError } from "@/lib/client";
import { MANAGER_ROLES, ROLE_LABEL, ROLES } from "@/lib/roles";

const input = "rounded-md border border-slate-300 px-2 py-1.5";

type Props = { members: Member[]; invitations: Invitation[]; myUserId: string; myRole: string };

export default function MembersPanel({ members, invitations, myUserId, myRole }: Props) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [link, setLink] = useState<string | null>(null);
  const canManage = MANAGER_ROLES.has(myRole);
  const isOwner = myRole === "owner";
  const assignable = ROLES.filter((r) => isOwner || r !== "owner");

  async function run(p: Promise<{ ok: boolean; error?: { code: string; message: string } }>) {
    setError(null);
    const res = await p;
    if (!res.ok && res.error) setError(describeError(res.error as never));
    router.refresh();
    return res.ok;
  }

  const editable = (m: Member) => canManage && m.user_id !== myUserId && (isOwner || m.role !== "owner");

  return (
    <div className="mt-6 space-y-10">
      {error && (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>
      )}

      <section>
        <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200">
          {members.map((m) => (
            <li key={m.membership_id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div>
                <p>{m.full_name}{m.user_id === myUserId && <span className="text-slate-500"> (you)</span>}</p>
                <p className="text-sm text-slate-500">{m.email}</p>
              </div>
              {editable(m) ? (
                <div className="flex items-center gap-2">
                  <select
                    aria-label={`Role for ${m.full_name}`}
                    className={input}
                    defaultValue={m.role}
                    onChange={(e) => run(apiCall("PATCH", `/organization/members/${m.membership_id}`, { role: e.target.value }))}
                  >
                    {assignable.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
                  </select>
                  <button
                    type="button"
                    className="rounded-md border border-slate-300 px-2 py-1.5 text-sm text-red-700 hover:bg-red-50"
                    onClick={() => {
                      if (window.confirm(`Remove ${m.full_name} from this organization?`)) {
                        run(apiCall("DELETE", `/organization/members/${m.membership_id}`));
                      }
                    }}
                  >
                    Remove
                  </button>
                </div>
              ) : (
                <span className="text-sm text-slate-600">{ROLE_LABEL[m.role] ?? m.role}</span>
              )}
            </li>
          ))}
        </ul>
      </section>

      {canManage && (
        <section>
          <h2 className="text-lg font-semibold">Invite someone</h2>
          <form
            className="mt-3 flex flex-wrap items-end gap-3"
            onSubmit={async (e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const data = Object.fromEntries(new FormData(form).entries());
              setError(null);
              setLink(null);
              const res = await apiPost<{ accept_url: string }>("/organization/invitations", data);
              if (!res.ok) setError(describeError(res.error));
              else {
                setLink(res.data.accept_url);
                form.reset();
              }
              router.refresh();
            }}
          >
            <label className="text-sm">
              Email
              <input name="email" type="email" required className={`${input} mt-1 block w-64`} />
            </label>
            <label className="text-sm">
              Role
              <select name="role" defaultValue="engineer" className={`${input} mt-1 block`}>
                {assignable.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
              </select>
            </label>
            <button type="submit" className="rounded-md bg-brand px-4 py-2 font-medium text-white hover:opacity-90">
              Create invitation
            </button>
          </form>
          {link && (
            <div className="mt-4 rounded-md border border-emerald-200 bg-emerald-50 p-3 text-sm">
              <p className="font-medium">Invitation created. Send this link to the person (it works once, for 7 days):</p>
              <div className="mt-2 flex gap-2">
                <input readOnly value={link} className={`${input} w-full font-mono text-xs`} onFocus={(e) => e.target.select()} />
                <button type="button" className="rounded-md border border-slate-300 px-3" onClick={() => navigator.clipboard.writeText(link)}>
                  Copy
                </button>
              </div>
              <p className="mt-2 text-slate-600">Email delivery comes once an email provider is chosen.</p>
            </div>
          )}

          <h3 className="mt-8 text-sm font-medium uppercase tracking-wide text-slate-500">Pending invitations</h3>
          {invitations.length === 0 ? (
            <p className="mt-2 text-sm text-slate-500">None.</p>
          ) : (
            <ul className="mt-2 divide-y divide-slate-200 rounded-lg border border-slate-200">
              {invitations.map((i) => (
                <li key={i.id} className="flex items-center justify-between px-4 py-3 text-sm">
                  <span>
                    {i.email} · {ROLE_LABEL[i.role] ?? i.role}
                    <span className="text-slate-500"> · expires {new Date(i.expires_at).toLocaleDateString()}</span>
                  </span>
                  <button
                    type="button"
                    className="text-red-700 hover:underline"
                    onClick={() => run(apiCall("DELETE", `/organization/invitations/${i.id}`))}
                  >
                    Revoke
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

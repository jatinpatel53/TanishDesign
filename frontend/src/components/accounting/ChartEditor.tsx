"use client";

import { useMemo, useState } from "react";

import Icon from "@/components/ui/Icon";
import { type Account, type AccountType, TYPE_LABEL } from "@/lib/accounting";
import { apiPatch, apiPost, describeError } from "@/lib/client";

type Done = (msg: string | null, err: string | null) => void;

function NewAccount({ groups, onDone }: { groups: string[]; onDone: Done }) {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [type, setType] = useState<AccountType>("expense");
  const [group, setGroup] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const r = await apiPost<Account>("/accounting/accounts", { code: code.trim(), name: name.trim(), type, group_name: group.trim() });
    setBusy(false);
    if (r.ok) {
      setCode("");
      setName("");
      onDone(`Account ${r.data.code} added.`, null);
    } else onDone(null, describeError(r.error));
  }
  return (
    <form onSubmit={submit} className="card card-body grid gap-3 sm:grid-cols-[7rem_1fr_9rem_1fr_auto] sm:items-end">
      <label className="field-label">
        Code
        <input required value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} pattern="[0-9A-Z][0-9A-Z.\-]{0,19}" placeholder="5930" className="input font-mono" />
      </label>
      <label className="field-label">
        Name
        <input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} placeholder="Insurance" className="input" />
      </label>
      <label className="field-label">
        Type
        <select value={type} onChange={(e) => setType(e.target.value as AccountType)} className="input">
          {(Object.keys(TYPE_LABEL) as AccountType[]).map((t) => (
            <option key={t} value={t}>
              {TYPE_LABEL[t]}
            </option>
          ))}
        </select>
      </label>
      <label className="field-label">
        Group
        <input required maxLength={80} list="account-groups" value={group} onChange={(e) => setGroup(e.target.value)} placeholder="Other expenses" className="input" />
        <datalist id="account-groups">
          {groups.map((g) => (
            <option key={g} value={g} />
          ))}
        </datalist>
      </label>
      <button type="submit" className="btn btn-secondary" disabled={busy}>
        <Icon name="plus" className="h-4 w-4" />
        Add account
      </button>
    </form>
  );
}

function Row({ a, onDone }: { a: Account; onDone: Done }) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(a.name);
  const [group, setGroup] = useState(a.group_name);
  const [busy, setBusy] = useState(false);
  async function patch(body: Partial<Pick<Account, "name" | "group_name" | "is_active">>, msg: string) {
    setBusy(true);
    const r = await apiPatch<Account>(`/accounting/accounts/${a.id}`, body);
    setBusy(false);
    if (r.ok) {
      setEditing(false);
      onDone(msg, null);
    } else onDone(null, describeError(r.error));
  }
  if (editing) {
    return (
      <tr>
        <td className="w-24 font-mono text-sm">{a.code}</td>
        <td>
          <input className="input" aria-label="Name" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </td>
        <td>
          <input className="input" aria-label="Group" maxLength={80} list="account-groups" value={group} onChange={(e) => setGroup(e.target.value)} />
        </td>
        <td className="whitespace-nowrap text-right">
          <button type="button" className="btn btn-primary btn-sm" disabled={busy || !name.trim() || !group.trim()} onClick={() => patch({ name: name.trim(), group_name: group.trim() }, `Account ${a.code} saved.`)}>
            Save
          </button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(false)}>
            Close
          </button>
        </td>
      </tr>
    );
  }
  return (
    <tr className={a.is_active ? "" : "opacity-50"}>
      <td className="w-24 font-mono text-sm">{a.code}</td>
      <td>
        {a.name}
        {a.system_key && <span className="ml-2 rounded bg-slate-100 px-1.5 text-xs text-slate-500">used by the app</span>}
      </td>
      <td className="text-slate-500">
        {a.group_name}
        {a.kind !== "general" && <span className="ml-2 capitalize">· {a.kind}</span>}
      </td>
      <td className="whitespace-nowrap text-right">
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(true)}>
          Edit
        </button>
        {!a.system_key && (
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => patch({ is_active: !a.is_active }, a.is_active ? `Account ${a.code} deactivated.` : `Account ${a.code} active again.`)}>
            {a.is_active ? "Deactivate" : "Activate"}
          </button>
        )}
      </td>
    </tr>
  );
}

/** Advanced: add accounts of any type, rename, regroup and deactivate. Accounts are never
 *  deleted; an account's type is fixed once posted to. */
export default function ChartEditor({ accounts, onDone }: { accounts: Account[]; onDone: Done }) {
  const groups = useMemo(() => [...new Set(accounts.map((a) => a.group_name))].sort(), [accounts]);
  const byType = useMemo(() => {
    const g: Partial<Record<AccountType, Account[]>> = {};
    for (const a of accounts) (g[a.type] ??= []).push(a);
    return g;
  }, [accounts]);
  return (
    <>
      <NewAccount groups={groups} onDone={onDone} />
      {(Object.keys(TYPE_LABEL) as AccountType[]).map((t) =>
        byType[t]?.length ? (
          <div key={t} className="card overflow-x-auto">
            <h3 className="px-4 pt-4 font-semibold text-slate-900">{TYPE_LABEL[t]}</h3>
            <table className="data-table">
              <tbody>
                {byType[t]!.map((a) => (
                  <Row key={`${a.id}-${a.name}-${a.group_name}-${a.is_active}`} a={a} onDone={onDone} />
                ))}
              </tbody>
            </table>
          </div>
        ) : null,
      )}
    </>
  );
}

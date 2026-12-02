"use client";

import { useState } from "react";

import { type ApiError, apiCall, apiGet, apiPatch } from "@/lib/client";
import { type PlatformSupplier, SUPPLIER_LABEL, SUPPLIER_TONE, type SupplierStatus, badge, day } from "@/lib/market";

type Report = (msg: string | null, e: ApiError | null) => void;

/** Approve, reject or suspend marketplace suppliers, and record their payout account. */
export default function SuppliersAdminPanel({ initial, report }: { initial: PlatformSupplier[]; report: Report }) {
  const [rows, setRows] = useState(initial);
  const [filter, setFilter] = useState<SupplierStatus | "">("pending");
  const [busy, setBusy] = useState(false);
  const [noteFor, setNoteFor] = useState<{ id: string; to: SupplierStatus } | null>(null);
  const [note, setNote] = useState("");
  const [accountFor, setAccountFor] = useState<string | null>(null);
  const [account, setAccount] = useState("");

  async function reload(st: SupplierStatus | "") {
    setFilter(st);
    const res = await apiGet<PlatformSupplier[]>(`/platform/market/suppliers${st ? `?status=${st}` : ""}`);
    if (res.ok) setRows(res.data);
    else report(null, res.error);
  }

  const replace = (s: PlatformSupplier) => setRows((all) => all.map((x) => (x.organization_id === s.organization_id ? s : x)));

  async function review(s: PlatformSupplier, to: SupplierStatus, why: string | null) {
    setBusy(true);
    const res = await apiPatch<PlatformSupplier>(`/platform/market/suppliers/${s.organization_id}`, { status: to, note: why });
    setBusy(false);
    if (!res.ok) return report(null, res.error);
    replace(res.data);
    setNoteFor(null);
    setNote("");
    report(`${s.name}: ${SUPPLIER_LABEL[to].toLowerCase()}.`, null);
  }

  async function saveAccount(s: PlatformSupplier) {
    setBusy(true);
    const res = await apiCall<PlatformSupplier>("PUT", `/platform/market/suppliers/${s.organization_id}/payout-account`, {
      account_id: account.trim() || null,
    });
    setBusy(false);
    if (!res.ok) return report(null, res.error);
    replace(res.data);
    setAccountFor(null);
    report(account.trim() ? `Payout account saved for ${s.name}.` : `Payout account removed for ${s.name}.`, null);
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">
        Check each new supplier&apos;s GSTIN on the GST portal before approving. To pay a supplier, create a Razorpay Route linked account for them
        (Razorpay Dashboard → Route → Linked accounts, with their KYC and bank details) and enter its <code>acc_…</code> id here.
      </p>
      <div className="flex flex-wrap gap-2">
        {(["pending", "approved", "rejected", "suspended", ""] as const).map((st) => (
          <button key={st || "all"} type="button" onClick={() => reload(st)} className={`btn btn-sm ${filter === st ? "btn-primary" : "btn-secondary"}`}>
            {st ? SUPPLIER_LABEL[st] : "All"}
          </button>
        ))}
      </div>
      {rows.length === 0 ? (
        <p className="card card-body text-sm text-slate-500">No suppliers here.</p>
      ) : (
        <ul className="space-y-3">
          {rows.map((s) => (
            <li key={s.organization_id} className="card card-body space-y-3 text-sm">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-semibold text-slate-900">
                    {s.name} <span className="font-normal text-slate-500">({s.legal_name})</span>
                  </p>
                  <p className="font-mono text-xs text-slate-600">GSTIN {s.gstin}</p>
                  <p className="text-slate-600">
                    {s.contact_email} · {s.contact_phone}
                  </p>
                  <p className="whitespace-pre-line text-slate-600">{s.address}</p>
                  {s.about && <p className="text-slate-500">{s.about}</p>}
                  <p className="text-xs text-slate-500">
                    Registered {day(s.created_at)} · {s.listings} products listed · {s.orders} paid orders
                    {s.account_status !== "active" && ` · account ${s.account_status}`}
                  </p>
                  {s.review_note && <p className="text-xs text-slate-500">Last note: {s.review_note}</p>}
                </div>
                <span className={`${badge} ${SUPPLIER_TONE[s.status]}`}>{SUPPLIER_LABEL[s.status]}</span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {s.status !== "approved" && (
                  <button type="button" disabled={busy} className="btn btn-primary btn-sm" onClick={() => review(s, "approved", null)}>
                    Approve
                  </button>
                )}
                {s.status === "pending" && (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => setNoteFor({ id: s.organization_id, to: "rejected" })}>
                    Ask for changes…
                  </button>
                )}
                {s.status === "approved" && (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => setNoteFor({ id: s.organization_id, to: "suspended" })}>
                    Suspend…
                  </button>
                )}
                <span className="ml-auto text-xs text-slate-600">
                  Payout account: {s.payout_account_id ? <code>{s.payout_account_id}</code> : <span className="text-amber-700">not set</span>}
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    setAccountFor(s.organization_id);
                    setAccount(s.payout_account_id ?? "");
                  }}
                >
                  {s.payout_account_id ? "Change" : "Set"}
                </button>
              </div>
              {noteFor?.id === s.organization_id && (
                <form
                  className="flex flex-wrap gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    review(s, noteFor.to, note.trim());
                  }}
                >
                  <input
                    required
                    maxLength={500}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    className="input min-w-64 flex-1"
                    placeholder={noteFor.to === "rejected" ? "What must they fix? (shown to the supplier)" : "Why? (shown to the supplier)"}
                  />
                  <button type="submit" disabled={busy} className="btn btn-danger btn-sm">
                    {noteFor.to === "rejected" ? "Send back" : "Suspend"}
                  </button>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setNoteFor(null)}>Cancel</button>
                </form>
              )}
              {accountFor === s.organization_id && (
                <form
                  className="flex flex-wrap gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    saveAccount(s);
                  }}
                >
                  <input value={account} onChange={(e) => setAccount(e.target.value)} pattern="[A-Za-z0-9_]{3,64}" className="input w-64 font-mono" placeholder="acc_XXXXXXXXXXXXXX" />
                  <button type="submit" disabled={busy} className="btn btn-primary btn-sm">Save</button>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAccountFor(null)}>Cancel</button>
                </form>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import Icon from "@/components/ui/Icon";
import { type Account, MODES, type Settlement, moneyAlways, today } from "@/lib/accounting";
import { apiPost, describeError } from "@/lib/client";

type Option = { id: string; name: string };
type Dir = "in" | "out";

function NewSettlement({ dir, parties, accounts, onClose }: { dir: Dir; parties: Option[]; accounts: Account[]; onClose: () => void }) {
  const router = useRouter();
  const [party, setParty] = useState(parties[0]?.id ?? "");
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState(today());
  const [mode, setMode] = useState("bank_transfer");
  const [account, setAccount] = useState(accounts.find((a) => a.kind === "bank")?.id ?? accounts[0]?.id ?? "");
  const [reference, setReference] = useState("");
  const [advance, setAdvance] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const r = await apiPost<Settlement>(dir === "in" ? "/accounting/receipts" : "/accounting/supplier-payments", {
      party_id: party,
      settle_date: date,
      amount,
      mode,
      account_id: account,
      reference: reference.trim() || null,
      allocations: advance ? [] : null,
    });
    setBusy(false);
    if (!r.ok) return setError(describeError(r.error));
    onClose();
    router.refresh();
  }
  const who = dir === "in" ? "Customer" : "Supplier";
  return (
    <form onSubmit={submit} className="card card-body space-y-3">
      <h2 className="section-title">{dir === "in" ? "Money received from a customer" : "Payment made to a supplier"}</h2>
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="field">
          <span className="label">{who}</span>
          <select className="input" required value={party} onChange={(e) => setParty(e.target.value)}>
            {parties.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">Amount (₹)</span>
          <input className="input" inputMode="decimal" required value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        <label className="field">
          <span className="label">Date</span>
          <input className="input" type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
        </label>
        <label className="field">
          <span className="label">Mode</span>
          <select className="input" value={mode} onChange={(e) => setMode(e.target.value)}>
            {MODES.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">{dir === "in" ? "Into" : "From"}</span>
          <select className="input" required value={account} onChange={(e) => setAccount(e.target.value)}>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">Reference</span>
          <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
        </label>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={advance} onChange={(e) => setAdvance(e.target.checked)} />
        Keep it all as an advance (don&apos;t set it against open {dir === "in" ? "invoices" : "bills"})
      </label>
      {error && <p className="alert-error">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary" disabled={busy || !party || !account}>
          {busy ? "Saving…" : "Save"}
        </button>
        <button type="button" className="btn btn-ghost" onClick={onClose}>
          Close
        </button>
      </div>
    </form>
  );
}

export default function MoneyBoard({ settlements, customers, suppliers, accounts }: { settlements: Settlement[]; customers: Option[]; suppliers: Option[]; accounts: Account[] }) {
  const router = useRouter();
  const [open, setOpen] = useState<Dir | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function cancel(s: Settlement) {
    const reason = window.prompt(`Why cancel ${s.number}?`);
    if (!reason || reason.trim().length < 3) return;
    const r = await apiPost<Settlement>(`/accounting/settlements/${s.id}/cancel`, { reason: reason.trim() });
    if (r.ok) router.refresh();
    else setError(describeError(r.error));
  }
  return (
    <div className="space-y-4">
      {open ? (
        <NewSettlement dir={open} parties={open === "in" ? customers : suppliers} accounts={accounts} onClose={() => setOpen(null)} />
      ) : (
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn btn-secondary" onClick={() => setOpen("out")} disabled={!suppliers.length || !accounts.length}>
            <Icon name="plus" className="h-4 w-4" />
            Pay a supplier
          </button>
          <button type="button" className="btn btn-primary" onClick={() => setOpen("in")} disabled={!customers.length || !accounts.length}>
            <Icon name="plus" className="h-4 w-4" />
            Record a receipt
          </button>
        </div>
      )}
      {error && <p className="alert-error">{error}</p>}
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Number</th>
              <th>From / to</th>
              <th>Against</th>
              <th className="text-right">In</th>
              <th className="text-right">Out</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {settlements.length === 0 && (
              <tr>
                <td colSpan={7} className="text-slate-500">
                  No receipts or payments yet.
                </td>
              </tr>
            )}
            {settlements.map((s) => (
              <tr key={s.id} className={s.status === "cancelled" ? "text-slate-400 line-through" : ""}>
                <td className="whitespace-nowrap">{s.settle_date}</td>
                <td className="font-mono text-sm">{s.number}</td>
                <td>
                  {s.party_name}
                  {s.reference && <span className="block text-xs text-slate-500">{s.reference}</span>}
                </td>
                <td className="text-xs">
                  {s.allocations.map((a) => a.document_number).join(", ")}
                  {Number(s.unallocated) > 0 && <span className="block text-amber-700">Advance {moneyAlways(s.unallocated)}</span>}
                </td>
                <td className="text-right tabular-nums">{s.direction === "in" ? moneyAlways(s.amount) : ""}</td>
                <td className="text-right tabular-nums">{s.direction === "out" ? moneyAlways(s.amount) : ""}</td>
                <td className="text-right">
                  {s.status === "posted" && (
                    <button type="button" className="btn btn-ghost btn-sm text-red-700" onClick={() => cancel(s)}>
                      Cancel
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

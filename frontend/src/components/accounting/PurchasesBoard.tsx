"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import NoteForm, { NotesTable, cancelNote } from "@/components/accounting/NoteForm";
import Icon from "@/components/ui/Icon";
import { type Account, type AdjustmentNote, type Bill, type Expense, GST_RATES, moneyAlways, today } from "@/lib/accounting";
import { apiPost, describeError } from "@/lib/client";

type Option = { id: string; name: string };
type LineDraft = { description: string; hsn_sac: string; quantity: string; unit_price: string; gst_rate: string; account_id: string };

const blank = (rate: string): LineDraft => ({ description: "", hsn_sac: "", quantity: "1", unit_price: "", gst_rate: rate, account_id: "" });
const acctLabel = (a: Account) => `${a.code} ${a.name}`;

function NewBill({ suppliers, accounts, gstFree, onClose }: { suppliers: Option[]; accounts: Account[]; gstFree: boolean; onClose: () => void }) {
  const router = useRouter();
  const [supplier, setSupplier] = useState(suppliers[0]?.id ?? "");
  const [number, setNumber] = useState("");
  const [date, setDate] = useState(today());
  const [due, setDue] = useState("");
  const [gstin, setGstin] = useState("");
  const [lines, setLines] = useState<LineDraft[]>([blank("18")]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const setLine = (i: number, k: keyof LineDraft, v: string) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)));
  const base = lines.reduce((s, l) => s + (Number(l.quantity) || 0) * (Number(l.unit_price) || 0), 0);
  const tax = lines.reduce((s, l) => s + (Number(l.quantity) || 0) * (Number(l.unit_price) || 0) * (Number(l.gst_rate) || 0) / 100, 0);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const r = await apiPost<Bill>("/accounting/bills", {
      supplier_id: supplier,
      supplier_invoice_number: number.trim(),
      bill_date: date,
      due_date: due || null,
      supplier_gstin: gstin.trim().toUpperCase() || null,
      lines: lines.map((l) => ({
        description: l.description.trim(),
        hsn_sac: l.hsn_sac.trim() || null,
        quantity: l.quantity,
        unit_price: l.unit_price || "0",
        gst_rate: l.gst_rate,
        account_id: l.account_id || null,
      })),
    });
    setBusy(false);
    if (!r.ok) return setError(describeError(r.error));
    onClose();
    router.refresh();
  }
  return (
    <form onSubmit={submit} className="card card-body space-y-3">
      <h2 className="section-title">Enter a supplier bill</h2>
      {gstFree && <p className="hint">Your books are not GST registered as regular, so GST on this bill is added to the cost; no input credit is claimed.</p>}
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="field">
          <span className="label">Supplier</span>
          <select className="input" required value={supplier} onChange={(e) => setSupplier(e.target.value)}>
            {suppliers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">Supplier&apos;s invoice number</span>
          <input className="input" required maxLength={40} value={number} onChange={(e) => setNumber(e.target.value)} />
        </label>
        <label className="field">
          <span className="label">Supplier GSTIN</span>
          <input className="input font-mono uppercase" maxLength={15} value={gstin} onChange={(e) => setGstin(e.target.value)} />
        </label>
        <label className="field">
          <span className="label">Bill date</span>
          <input className="input" type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
        </label>
        <label className="field">
          <span className="label">Due date</span>
          <input className="input" type="date" value={due} onChange={(e) => setDue(e.target.value)} />
        </label>
      </div>
      <div className="overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Description</th>
              <th>HSN/SAC</th>
              <th>Qty</th>
              <th>Rate (₹)</th>
              <th>GST %</th>
              <th>Book to</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={i}>
                <td><input className="input" required aria-label="Description" value={l.description} onChange={(e) => setLine(i, "description", e.target.value)} /></td>
                <td><input className="input w-24 font-mono" aria-label="HSN or SAC" value={l.hsn_sac} onChange={(e) => setLine(i, "hsn_sac", e.target.value)} /></td>
                <td><input className="input w-20" inputMode="decimal" required aria-label="Quantity" value={l.quantity} onChange={(e) => setLine(i, "quantity", e.target.value)} /></td>
                <td><input className="input w-28" inputMode="decimal" required aria-label="Rate" value={l.unit_price} onChange={(e) => setLine(i, "unit_price", e.target.value)} /></td>
                <td>
                  <select className="input w-20" aria-label="GST rate" value={l.gst_rate} onChange={(e) => setLine(i, "gst_rate", e.target.value)}>
                    {GST_RATES.map((r) => <option key={r} value={r}>{r}</option>)}
                  </select>
                </td>
                <td>
                  <select className="input" aria-label="Account" value={l.account_id} onChange={(e) => setLine(i, "account_id", e.target.value)}>
                    <option value="">Purchases</option>
                    {accounts.map((a) => <option key={a.id} value={a.id}>{acctLabel(a)}</option>)}
                  </select>
                </td>
                <td>
                  {lines.length > 1 && (
                    <button type="button" className="btn btn-ghost btn-sm" aria-label="Remove line" onClick={() => setLines(lines.filter((_, j) => j !== i))}>
                      <Icon name="close" className="h-4 w-4" />
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines([...lines, blank("18")])}>
          <Icon name="plus" className="h-4 w-4" /> Add line
        </button>
        <span className="tabular-nums text-slate-600">
          Before tax {moneyAlways(base)} · GST {moneyAlways(tax)} · About ₹ {moneyAlways(Math.round(base + tax))}
        </span>
      </div>
      {error && <p className="alert-error">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary" disabled={busy || !supplier}>{busy ? "Saving…" : "Post bill"}</button>
        <button type="button" className="btn btn-ghost" onClick={onClose}>Close</button>
      </div>
    </form>
  );
}

function NewExpense({ accounts, moneyAccounts, onClose }: { accounts: Account[]; moneyAccounts: Account[]; onClose: () => void }) {
  const router = useRouter();
  const general = accounts.filter((a) => a.type === "expense");
  const [account, setAccount] = useState(general[0]?.id ?? "");
  const [from, setFrom] = useState(moneyAccounts.find((a) => a.kind === "cash")?.id ?? moneyAccounts[0]?.id ?? "");
  const [date, setDate] = useState(today());
  const [amount, setAmount] = useState("");
  const [rate, setRate] = useState("0");
  const [vendor, setVendor] = useState("");
  const [gstin, setGstin] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const r = await apiPost<Expense>("/accounting/expenses", {
      expense_date: date,
      account_id: account,
      paid_from_account_id: from,
      amount,
      gst_rate: rate,
      vendor_name: vendor.trim() || null,
      vendor_gstin: gstin.trim().toUpperCase() || null,
      notes: notes.trim() || null,
    });
    setBusy(false);
    if (!r.ok) return setError(describeError(r.error));
    onClose();
    router.refresh();
  }
  return (
    <form onSubmit={submit} className="card card-body space-y-3">
      <h2 className="section-title">Record an expense</h2>
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="field">
          <span className="label">Expense</span>
          <select className="input" required value={account} onChange={(e) => setAccount(e.target.value)}>
            {general.map((a) => <option key={a.id} value={a.id}>{acctLabel(a)}</option>)}
          </select>
        </label>
        <label className="field">
          <span className="label">Amount before GST (₹)</span>
          <input className="input" inputMode="decimal" required value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        <label className="field">
          <span className="label">GST %</span>
          <select className="input" value={rate} onChange={(e) => setRate(e.target.value)}>
            {GST_RATES.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
        <label className="field">
          <span className="label">Paid from</span>
          <select className="input" required value={from} onChange={(e) => setFrom(e.target.value)}>
            {moneyAccounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
        <label className="field">
          <span className="label">Date</span>
          <input className="input" type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
        </label>
        <label className="field">
          <span className="label">Paid to</span>
          <input className="input" maxLength={200} value={vendor} onChange={(e) => setVendor(e.target.value)} />
        </label>
        <label className="field">
          <span className="label">Vendor GSTIN</span>
          <input className="input font-mono uppercase" maxLength={15} value={gstin} onChange={(e) => setGstin(e.target.value)} />
        </label>
        <label className="field sm:col-span-2">
          <span className="label">Notes</span>
          <input className="input" maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </label>
      </div>
      {error && <p className="alert-error">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary" disabled={busy || !account || !from}>{busy ? "Saving…" : "Save expense"}</button>
        <button type="button" className="btn btn-ghost" onClick={onClose}>Close</button>
      </div>
    </form>
  );
}

export default function PurchasesBoard({
  bills,
  expenses,
  suppliers,
  costAccounts,
  moneyAccounts,
  gstFree,
  notes,
  canNotes,
}: {
  bills: Bill[];
  expenses: Expense[];
  suppliers: Option[];
  costAccounts: Account[];
  moneyAccounts: Account[];
  gstFree: boolean;
  notes: AdjustmentNote[];
  canNotes: boolean;
}) {
  const router = useRouter();
  const [open, setOpen] = useState<"bill" | "expense" | null>(null);
  const [noteFor, setNoteFor] = useState<Bill | null>(null);
  const [error, setError] = useState<string | null>(null);
  const name = (id: string) => costAccounts.find((a) => a.id === id)?.name ?? "";
  async function cancel(path: string, label: string) {
    const reason = window.prompt(`Why cancel ${label}?`);
    if (!reason || reason.trim().length < 3) return;
    const r = await apiPost<unknown>(`${path}/cancel`, { reason: reason.trim() });
    if (r.ok) router.refresh();
    else setError(describeError(r.error));
  }
  return (
    <div className="space-y-6">
      {open === "bill" && <NewBill suppliers={suppliers} accounts={costAccounts} gstFree={gstFree} onClose={() => setOpen(null)} />}
      {open === "expense" && <NewExpense accounts={costAccounts} moneyAccounts={moneyAccounts} onClose={() => setOpen(null)} />}
      {noteFor && (
        <NoteForm
          kind="debit"
          documentId={noteFor.id}
          documentNumber={`${noteFor.number} (${noteFor.supplier_invoice_number})`}
          withGst
          intra={Number(noteFor.igst) === 0}
          onClose={() => setNoteFor(null)}
          onDone={() => {
            setNoteFor(null);
            router.refresh();
          }}
        />
      )}
      {!open && !noteFor && (
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn btn-secondary" onClick={() => setOpen("expense")} disabled={!moneyAccounts.length}>
            <Icon name="plus" className="h-4 w-4" /> Record an expense
          </button>
          <button type="button" className="btn btn-primary" onClick={() => setOpen("bill")} disabled={!suppliers.length}>
            <Icon name="plus" className="h-4 w-4" /> Enter a bill
          </button>
        </div>
      )}
      {error && <p className="alert-error">{error}</p>}
      <section aria-label="Supplier bills">
        <h2 className="section-title mb-2">Supplier bills</h2>
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Number</th>
                <th>Supplier</th>
                <th>Their number</th>
                <th className="text-right">Total</th>
                <th className="text-right">Balance</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {bills.length === 0 && <tr><td colSpan={7} className="text-slate-500">No bills yet.</td></tr>}
              {bills.map((b) => (
                <tr key={b.id} className={b.status === "cancelled" ? "text-slate-400 line-through" : ""}>
                  <td className="whitespace-nowrap">{b.bill_date}</td>
                  <td className="font-mono text-sm">{b.number}</td>
                  <td>
                    {b.supplier_name}
                    {b.itc_claimed && <span className="ml-2 rounded bg-emerald-50 px-1.5 text-xs text-emerald-800">ITC</span>}
                  </td>
                  <td className="font-mono text-sm">{b.supplier_invoice_number}</td>
                  <td className="text-right tabular-nums">{moneyAlways(b.total)}</td>
                  <td className="text-right tabular-nums">{b.status === "posted" ? moneyAlways(b.balance) : ""}</td>
                  <td className="text-right">
                    {b.status === "posted" && canNotes && (
                      <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setOpen(null); setNoteFor(b); }}>Debit note</button>
                    )}
                    {b.status === "posted" && (
                      <button type="button" className="btn btn-ghost btn-sm text-red-700" onClick={() => cancel(`/accounting/bills/${b.id}`, b.number)}>Cancel</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {notes.length > 0 && (
        <section aria-label="Debit notes">
          <h2 className="section-title mb-2">Debit notes</h2>
          <NotesTable
            notes={notes}
            onCancel={async (n) => {
              const err = await cancelNote(n);
              if (err) setError(err);
              else router.refresh();
            }}
          />
        </section>
      )}
      <section aria-label="Expenses">
        <h2 className="section-title mb-2">Expenses</h2>
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Number</th>
                <th>Expense</th>
                <th>Paid to</th>
                <th className="text-right">Total</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {expenses.length === 0 && <tr><td colSpan={6} className="text-slate-500">No expenses yet.</td></tr>}
              {expenses.map((x) => (
                <tr key={x.id} className={x.status === "cancelled" ? "text-slate-400 line-through" : ""}>
                  <td className="whitespace-nowrap">{x.expense_date}</td>
                  <td className="font-mono text-sm">{x.number}</td>
                  <td>{name(x.account_id)}</td>
                  <td>{x.vendor_name}</td>
                  <td className="text-right tabular-nums">{moneyAlways(x.total)}</td>
                  <td className="text-right">
                    {x.status === "posted" && (
                      <button type="button" className="btn btn-ghost btn-sm text-red-700" onClick={() => cancel(`/accounting/expenses/${x.id}`, x.number)}>Cancel</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

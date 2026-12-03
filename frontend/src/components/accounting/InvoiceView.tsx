"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { StatusBadge } from "@/components/accounting/InvoicesBoard";
import NoteForm, { NotesTable, cancelNote } from "@/components/accounting/NoteForm";
import Icon from "@/components/ui/Icon";
import { type Account, type AdjustmentNote, GST_STATES, type Invoice, MODES, type Settlement, moneyAlways, today } from "@/lib/accounting";
import { apiCall, apiPost, describeError } from "@/lib/client";

const stateName = (code: string) => GST_STATES.find(([c]) => c === code)?.[1] ?? code;

function ReceiptForm({ inv, accounts, onDone }: { inv: Invoice; accounts: Account[]; onDone: () => void }) {
  const foreign = inv.currency_code !== "INR";
  const [amount, setAmount] = useState(foreign ? (inv.foreign_balance ?? "") : inv.balance);
  const [rate, setRate] = useState(inv.exchange_rate ?? "");
  const [date, setDate] = useState(today());
  const [mode, setMode] = useState("bank_transfer");
  const [account, setAccount] = useState(accounts.find((a) => a.kind === "bank")?.id ?? accounts[0]?.id ?? "");
  const [reference, setReference] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const toInvoice = Math.min(Number(amount), Number(inv.balance)).toFixed(2);
    const r = foreign
      ? await apiPost<Settlement>("/accounting/receipts/foreign", {
          invoice_id: inv.id,
          settle_date: date,
          foreign_amount: amount,
          exchange_rate: rate,
          account_id: account,
          mode: mode === "bank_transfer" || mode === "card" ? mode : "other",
          reference: reference.trim() || null,
        })
      : await apiPost<Settlement>("/accounting/receipts", {
      party_id: inv.customer_id,
      settle_date: date,
      amount,
      mode,
      account_id: account,
      reference: reference.trim() || null,
      allocations: [{ document_id: inv.id, amount: toInvoice }],
    });
    setBusy(false);
    if (r.ok) onDone();
    else setError(describeError(r.error));
  }
  return (
    <form onSubmit={submit} className="card card-body space-y-3" aria-label="Record a receipt">
      <h2 className="section-title">Record a receipt</h2>
      <p className="hint">
        {foreign
          ? `Enter what the customer paid in ${inv.currency_code} and the rate the bank gave you. The difference from the invoice's rate is posted as an exchange gain or loss.`
          : "Anything above the balance is kept as an advance from the customer."}
      </p>
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="field">
          <span className="label">Amount ({foreign ? inv.currency_code : "₹"})</span>
          <input className="input" inputMode="decimal" required value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        {foreign && (
          <label className="field">
            <span className="label">Rate received (₹ per {inv.currency_code})</span>
            <input className="input" inputMode="decimal" required value={rate} onChange={(e) => setRate(e.target.value)} />
          </label>
        )}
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
          <span className="label">Into</span>
          <select className="input" required value={account} onChange={(e) => setAccount(e.target.value)}>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field sm:col-span-2">
          <span className="label">Reference (UTR, cheque number)</span>
          <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
        </label>
      </div>
      {error && <p className="alert-error">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary" disabled={busy}>
          {busy ? "Saving…" : "Save receipt"}
        </button>
        <button type="button" className="btn btn-ghost" onClick={onDone}>
          Close
        </button>
      </div>
    </form>
  );
}

export default function InvoiceView({
  initial,
  moneyAccounts,
  receipts,
  notes,
  canNotes,
}: {
  initial: Invoice;
  moneyAccounts: Account[];
  receipts: Settlement[];
  notes: AdjustmentNote[];
  canNotes: boolean;
}) {
  const router = useRouter();
  const [inv, setInv] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [panel, setPanel] = useState<"none" | "receipt" | "cancel" | "note">("none");
  const [reason, setReason] = useState("");

  async function act(path: string, body?: unknown) {
    setBusy(true);
    const r = await apiPost<Invoice>(`/accounting/invoices/${inv.id}/${path}`, body);
    setBusy(false);
    if (!r.ok) return setError(describeError(r.error));
    setError(null);
    setInv(r.data);
    setPanel("none");
    router.refresh();
  }
  async function discard() {
    setBusy(true);
    const r = await apiCall<void>("DELETE", `/accounting/invoices/${inv.id}`);
    setBusy(false);
    if (r.ok) router.push("/app/accounting/invoices");
    else setError(describeError(r.error));
  }
  const tax = inv.supply_type === "intra" ? [["CGST", inv.cgst], ["SGST", inv.sgst]] : [["IGST", inv.igst]];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge s={inv.payment_status} />
        <span className="flex-1" />
        <a href={`/api/v1/accounting/invoices/${inv.id}/pdf`} target="_blank" rel="noopener" className="btn btn-secondary">
          <Icon name="file" className="h-4 w-4" />
          PDF
        </a>
        {inv.status === "draft" && (
          <>
            <button type="button" className="btn btn-ghost text-red-700" disabled={busy} onClick={discard}>
              Discard draft
            </button>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => act("issue")}>
              {busy ? "Issuing…" : "Issue invoice"}
            </button>
          </>
        )}
        {inv.status === "issued" && (
          <>
            <button type="button" className="btn btn-ghost text-red-700" disabled={busy} onClick={() => setPanel("cancel")}>
              Cancel invoice
            </button>
            {canNotes && (
              <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => setPanel("note")}>
                Credit note
              </button>
            )}
            {Number(inv.balance) > 0 && (
              <button type="button" className="btn btn-primary" disabled={busy || !moneyAccounts.length} onClick={() => setPanel("receipt")}>
                Record receipt
              </button>
            )}
          </>
        )}
      </div>
      {inv.status === "draft" && <p className="hint">Issuing gives the invoice its number and posts it to the books. After that it can only be cancelled, not edited.</p>}
      {error && <p className="alert-error">{error}</p>}
      {panel === "receipt" && <ReceiptForm inv={inv} accounts={moneyAccounts} onDone={() => { setPanel("none"); router.refresh(); }} />}
      {panel === "note" && (
        <NoteForm
          kind="credit"
          documentId={inv.id}
          documentNumber={inv.number ?? ""}
          withGst={inv.kind === "tax_invoice"}
          intra={inv.supply_type === "intra"}
          onClose={() => setPanel("none")}
          onDone={() => {
            setPanel("none");
            router.refresh();
          }}
        />
      )}
      {panel === "cancel" && (
        <form
          className="card card-body space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            act("cancel", { reason: reason.trim() });
          }}
        >
          <h2 className="section-title">Cancel this invoice</h2>
          <p className="hint">The invoice keeps its number and a reversing entry is posted. Cancel any receipts against it first.</p>
          <label className="field">
            <span className="label">Reason</span>
            <input className="input" required minLength={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <div className="flex gap-2">
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Cancel invoice
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setPanel("none")}>
              Keep it
            </button>
          </div>
        </form>
      )}
      <div className="grid gap-4 lg:grid-cols-3">
        <section className="card card-body text-sm lg:col-span-2">
          <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
            <div>
              <dt className="text-slate-500">Customer</dt>
              <dd className="font-medium text-slate-900">{inv.customer_name}</dd>
              {inv.customer_gstin && <dd className="font-mono text-xs">{inv.customer_gstin}</dd>}
              {inv.billing_address && <dd className="whitespace-pre-line text-slate-600">{inv.billing_address}</dd>}
            </div>
            <div className="space-y-1">
              <p><span className="text-slate-500">Date</span> {inv.invoice_date}</p>
              {inv.due_date && <p><span className="text-slate-500">Due</span> {inv.due_date}</p>}
              <p><span className="text-slate-500">Place of supply</span> {stateName(inv.place_of_supply)} ({inv.place_of_supply})</p>
              {inv.cancel_reason && <p className="text-red-700">Cancelled: {inv.cancel_reason}</p>}
            </div>
          </dl>
          {inv.notes && <p className="mt-3 whitespace-pre-line text-slate-600">{inv.notes}</p>}
        </section>
        <section className="card card-body text-sm">
          <dl className="space-y-1 tabular-nums">
            <div className="flex justify-between"><dt>Taxable value</dt><dd>{moneyAlways(inv.subtotal)}</dd></div>
            {inv.kind === "tax_invoice" && tax.map(([l, v]) => <div key={l} className="flex justify-between"><dt>{l}</dt><dd>{moneyAlways(v)}</dd></div>)}
            {Number(inv.round_off) !== 0 && <div className="flex justify-between"><dt>Round off</dt><dd>{moneyAlways(inv.round_off)}</dd></div>}
            <div className="flex justify-between border-t border-slate-200 pt-1 font-semibold text-slate-900"><dt>Total</dt><dd>₹ {moneyAlways(inv.total)}</dd></div>
            {inv.status === "issued" && (
              <>
                <div className="flex justify-between"><dt>Received</dt><dd>{moneyAlways(inv.paid)}</dd></div>
                {inv.currency_code !== "INR" && (
                  <div className="flex justify-between">
                    <dt>
                      In {inv.currency_code} at {inv.exchange_rate}
                    </dt>
                    <dd>
                      {inv.foreign_total} total, {inv.foreign_balance} due
                    </dd>
                  </div>
                )}
                {Number(inv.credited) > 0 && <div className="flex justify-between"><dt>Credit notes</dt><dd>{moneyAlways(inv.credited)}</dd></div>}
                <div className="flex justify-between font-semibold"><dt>Balance</dt><dd>{moneyAlways(inv.balance)}</dd></div>
              </>
            )}
          </dl>
        </section>
      </div>
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>#</th>
              <th>Description</th>
              <th>HSN/SAC</th>
              <th className="text-right">Qty</th>
              <th className="text-right">Rate</th>
              <th className="text-right">Disc %</th>
              <th className="text-right">Taxable</th>
              <th className="text-right">GST %</th>
              <th className="text-right">Tax</th>
            </tr>
          </thead>
          <tbody>
            {(inv.lines ?? []).map((l) => (
              <tr key={l.line_no}>
                <td>{l.line_no}</td>
                <td>{l.description}</td>
                <td className="font-mono text-xs">{l.hsn_sac}</td>
                <td className="text-right tabular-nums">{Number(l.quantity)} {l.unit_code}</td>
                <td className="text-right tabular-nums">{moneyAlways(l.unit_price)}</td>
                <td className="text-right tabular-nums">{Number(l.discount_percent) || ""}</td>
                <td className="text-right tabular-nums">{moneyAlways(l.taxable_value)}</td>
                <td className="text-right tabular-nums">{Number(l.gst_rate)}</td>
                <td className="text-right tabular-nums">{moneyAlways(Number(l.cgst) + Number(l.sgst) + Number(l.igst))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {notes.length > 0 && (
        <section aria-label="Credit notes" className="space-y-2">
          <h2 className="section-title">Credit notes</h2>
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
      {receipts.length > 0 && (
        <section className="card overflow-x-auto" aria-label="Receipts">
          <h2 className="section-title px-4 pt-4">Receipts</h2>
          <table className="data-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Number</th>
                <th>Mode</th>
                <th>Reference</th>
                <th className="text-right">Against this invoice</th>
              </tr>
            </thead>
            <tbody>
              {receipts.map((r) => (
                <tr key={r.id}>
                  <td>{r.settle_date}</td>
                  <td className="font-mono text-sm">{r.number}</td>
                  <td>{MODES.find(([v]) => v === r.mode)?.[1] ?? r.mode}</td>
                  <td>{r.reference}</td>
                  <td className="text-right tabular-nums">{moneyAlways(r.allocations.find((a) => a.document_id === inv.id)?.amount ?? 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}

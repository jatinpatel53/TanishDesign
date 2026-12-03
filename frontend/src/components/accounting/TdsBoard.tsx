"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { type Account, type Bill, type Invoice, type TdsEntry, type TdsRegister, type TdsSection, moneyAlways } from "@/lib/accounting";
import { apiPost, describeError } from "@/lib/client";

type Props = { fy: string; reg: TdsRegister; sections: TdsSection[]; bills: Bill[]; invoices: Invoice[]; banks: Account[] };

const fmtDate = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN");

function EntriesTable({ rows, onCancel, busy }: { rows: TdsEntry[]; onCancel: (e: TdsEntry) => void; busy: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Party</th>
            <th>Document</th>
            <th>Section</th>
            <th className="text-right">On</th>
            <th className="text-right">Rate</th>
            <th className="text-right">TDS</th>
            <th>Deposit</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={9} className="text-slate-500">
                None this year.
              </td>
            </tr>
          )}
          {rows.map((e) => (
            <tr key={e.id} className={e.status === "cancelled" ? "text-slate-400 line-through" : undefined}>
              <td className="whitespace-nowrap">{fmtDate(e.entry_date)}</td>
              <td>
                {e.party_name}
                <span className="block font-mono text-xs text-slate-500">{e.pan ?? "No PAN"}</span>
              </td>
              <td className="font-mono text-xs">{e.document_number ?? "—"}</td>
              <td className="text-xs">{e.act_reference}</td>
              <td className="text-right tabular-nums">{moneyAlways(e.base_amount)}</td>
              <td className="text-right tabular-nums">{Number(e.rate)}%</td>
              <td className="text-right tabular-nums">{moneyAlways(e.amount)}</td>
              <td className="whitespace-nowrap text-xs">
                {e.direction === "suffered" ? (e.certificate ? `Certificate ${e.certificate}` : "—") : e.challan_id ? "Deposited" : e.due_date ? `Due ${fmtDate(e.due_date)}` : ""}
              </td>
              <td className="text-right">
                {e.status === "posted" && !e.challan_id && (
                  <button type="button" className="link text-sm" disabled={busy} onClick={() => onCancel(e)}>
                    Cancel
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function TdsBoard({ fy, reg, sections, bills, invoices, banks }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [d, setD] = useState({ bill_id: "", section: "contractor", deducted_on: "", pan: "", base_amount: "" });
  const [s, setS] = useState({ invoice_id: "", section: "contractor", deducted_on: "", amount: "", certificate: "" });
  const [ch, setCh] = useState({ period: reg.to_deposit[0]?.period ?? "", paid_on: "", bank_account_id: banks[0]?.id ?? "", challan_number: "", bsr_code: "" });
  const start = Number(fy.slice(0, 4));
  const yearLabel = (y: number) => `${y}-${String((y + 1) % 100).padStart(2, "0")}`;
  const sec = sections.find((x) => x.key === d.section);

  async function act<T>(p: Promise<{ ok: true; data: T } | { ok: false; error: { code: string; message: string } }>, msg: (x: T) => string) {
    setBusy(true);
    const r = await p;
    setBusy(false);
    if (!r.ok) {
      setNotice(null);
      setError(describeError(r.error));
      return false;
    }
    setError(null);
    setNotice(msg(r.data));
    router.refresh();
    return true;
  }

  const cancel = (e: TdsEntry) => {
    if (window.confirm(`Cancel TDS ${e.number}? The bill or invoice is open for that amount again.`))
      act(apiPost<TdsEntry>(`/accounting/tds/entries/${e.id}/cancel`, {}), () => `${e.number} cancelled.`);
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-slate-600">Financial year</span>
        {[start - 1, start, start + 1].map((y) => (
          <button key={y} type="button" className={`btn ${y === start ? "btn-primary" : "btn-secondary"}`} onClick={() => router.push(`/app/accounting/tds?fy=${yearLabel(y)}`)}>
            {yearLabel(y)}
          </button>
        ))}
      </div>

      {error && (
        <p role="alert" className="alert-error">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="alert-success">
          {notice}
        </p>
      )}

      <div className="grid gap-3 sm:grid-cols-3">
        {[
          ["Deducted", reg.deducted_total],
          ["Deposited", reg.deposited_total],
          ["Deducted by customers", reg.suffered_total],
        ].map(([k, v]) => (
          <div key={k} className="card card-body">
            <p className="text-xs uppercase tracking-wide text-slate-500">{k}</p>
            <p className="mt-1 text-lg font-semibold tabular-nums">{moneyAlways(v)}</p>
          </div>
        ))}
      </div>

      <form
        className="card card-body space-y-3"
        onSubmit={async (e) => {
          e.preventDefault();
          await act(apiPost<{ amount: string; interest: string }>("/accounting/tds/challans", ch), (c) => `Deposited ${moneyAlways(c.amount)}${Number(c.interest) ? ` with ${moneyAlways(c.interest)} interest for late deposit` : ""}.`);
        }}
      >
        <p className="font-medium text-slate-900">Deposit TDS</p>
        {reg.to_deposit.length === 0 ? (
          <p className="text-sm text-slate-600">Nothing waiting to be deposited.</p>
        ) : (
          <>
            <ul className="text-sm">
              {reg.to_deposit.map((m) => (
                <li key={m.period} className={m.overdue ? "text-red-700" : "text-slate-700"}>
                  {m.period}: {moneyAlways(m.amount)}, due {fmtDate(m.due_date)}
                  {m.overdue ? " (late: interest of 1.5% a month is added)" : ""}
                </li>
              ))}
            </ul>
            <div className="grid gap-3 sm:grid-cols-5">
              <label className="block">
                <span className="field-label">Month</span>
                <select className="input" value={ch.period} onChange={(e) => setCh({ ...ch, period: e.target.value })}>
                  {reg.to_deposit.map((m) => (
                    <option key={m.period} value={m.period}>
                      {m.period}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="field-label">Paid on</span>
                <input type="date" className="input" required value={ch.paid_on} onChange={(e) => setCh({ ...ch, paid_on: e.target.value })} />
              </label>
              <label className="block">
                <span className="field-label">From bank</span>
                <select className="input" required value={ch.bank_account_id} onChange={(e) => setCh({ ...ch, bank_account_id: e.target.value })}>
                  {banks.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.code} {b.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="field-label">Challan number</span>
                <input className="input font-mono" required pattern="[0-9]{1,10}" value={ch.challan_number} onChange={(e) => setCh({ ...ch, challan_number: e.target.value })} />
              </label>
              <label className="block">
                <span className="field-label">BSR code</span>
                <input className="input font-mono" required pattern="[0-9]{7}" value={ch.bsr_code} onChange={(e) => setCh({ ...ch, bsr_code: e.target.value })} />
              </label>
            </div>
            <div className="flex justify-end">
              <button type="submit" className="btn btn-primary" disabled={busy}>
                Record deposit
              </button>
            </div>
          </>
        )}
      </form>

      <form
        className="card card-body space-y-3"
        onSubmit={async (e) => {
          e.preventDefault();
          const ok = await act(
            apiPost<TdsEntry>("/accounting/tds/deductions", { ...d, pan: d.pan.trim().toUpperCase() || null, base_amount: d.base_amount || null }),
            (x) => `TDS of ${moneyAlways(x.amount)} at ${Number(x.rate)}% deducted from ${x.party_name}.`,
          );
          if (ok) setD({ ...d, bill_id: "", pan: "", base_amount: "" });
        }}
      >
        <div className="text-sm text-slate-600">
          <p className="font-medium text-slate-900">Deduct TDS from a supplier bill</p>
          <p>On the value before GST, rounded to the rupee. The PAN is taken from the supplier&apos;s GSTIN when you leave it empty; without a PAN the rate is 20%.</p>
        </div>
        <div className="grid gap-3 sm:grid-cols-5">
          <label className="block sm:col-span-2">
            <span className="field-label">Bill</span>
            <select className="input" required value={d.bill_id} onChange={(e) => setD({ ...d, bill_id: e.target.value })}>
              <option value="">Choose…</option>
              {bills.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.supplier_name} · {b.supplier_invoice_number} · {moneyAlways(b.subtotal)} before GST
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="field-label">Section</span>
            <select className="input" value={d.section} onChange={(e) => setD({ ...d, section: e.target.value })}>
              {sections.map((x) => (
                <option key={x.key} value={x.key}>
                  {x.label} ({x.old_section})
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="field-label">Deducted on</span>
            <input type="date" className="input" required value={d.deducted_on} onChange={(e) => setD({ ...d, deducted_on: e.target.value })} />
          </label>
          <label className="block">
            <span className="field-label">Supplier PAN</span>
            <input className="input font-mono" pattern="[A-Za-z]{5}[0-9]{4}[A-Za-z]" value={d.pan} onChange={(e) => setD({ ...d, pan: e.target.value })} />
          </label>
        </div>
        {sec && (
          <p className="text-xs text-slate-500">
            {sec.act_reference}: {Number(sec.rate_individual) === Number(sec.rate_other) ? `${Number(sec.rate_other)}%` : `${Number(sec.rate_individual)}% for individuals and HUFs, ${Number(sec.rate_other)}% for others`}. Applies above {sec.threshold}.
          </p>
        )}
        <div className="flex justify-end">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            Deduct
          </button>
        </div>
      </form>

      <section className="card space-y-2 pt-4">
        <div className="flex items-center justify-between px-5">
          <h2 className="text-base font-semibold text-slate-900">Deducted</h2>
          <span className="text-sm">
            Quarterly statement data:{" "}
            {["Q1", "Q2", "Q3", "Q4"].map((q) => (
              <a key={q} className="link ml-2" href={`/api/v1/accounting/tds/returns/${fy}/${q}`}>
                {q}
              </a>
            ))}
          </span>
        </div>
        <EntriesTable rows={reg.deducted} onCancel={cancel} busy={busy} />
      </section>

      <form
        className="card card-body space-y-3"
        onSubmit={async (e) => {
          e.preventDefault();
          const ok = await act(apiPost<TdsEntry>("/accounting/tds/suffered", { ...s, certificate: s.certificate.trim() || null }), (x) => `TDS of ${moneyAlways(x.amount)} by ${x.party_name} recorded.`);
          if (ok) setS({ ...s, invoice_id: "", amount: "", certificate: "" });
        }}
      >
        <div className="text-sm text-slate-600">
          <p className="font-medium text-slate-900">TDS a customer deducted from your invoice</p>
          <p>It settles that part of the invoice and is claimed back in your income-tax return. Check it against Form 26AS / AIS.</p>
        </div>
        <div className="grid gap-3 sm:grid-cols-5">
          <label className="block sm:col-span-2">
            <span className="field-label">Invoice</span>
            <select className="input" required value={s.invoice_id} onChange={(e) => setS({ ...s, invoice_id: e.target.value })}>
              <option value="">Choose…</option>
              {invoices.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.number} · {i.customer_name} · {moneyAlways(i.balance)} due
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="field-label">Section</span>
            <select className="input" value={s.section} onChange={(e) => setS({ ...s, section: e.target.value })}>
              {sections.map((x) => (
                <option key={x.key} value={x.key}>
                  {x.label} ({x.old_section})
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="field-label">Deducted on</span>
            <input type="date" className="input" required value={s.deducted_on} onChange={(e) => setS({ ...s, deducted_on: e.target.value })} />
          </label>
          <label className="block">
            <span className="field-label">Amount</span>
            <input className="input" required inputMode="decimal" value={s.amount} onChange={(e) => setS({ ...s, amount: e.target.value })} />
          </label>
        </div>
        <div className="flex justify-end">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            Record
          </button>
        </div>
      </form>

      <section className="card space-y-2 pt-4">
        <h2 className="px-5 text-base font-semibold text-slate-900">Deducted by customers</h2>
        <EntriesTable rows={reg.suffered} onCancel={cancel} busy={busy} />
      </section>

      {reg.challans.length > 0 && (
        <section className="card overflow-x-auto pt-4">
          <h2 className="px-5 text-base font-semibold text-slate-900">Deposits</h2>
          <table className="data-table">
            <thead>
              <tr>
                <th>Month</th>
                <th>Paid on</th>
                <th>Challan</th>
                <th className="text-right">TDS</th>
                <th className="text-right">Interest</th>
              </tr>
            </thead>
            <tbody>
              {reg.challans.map((c) => (
                <tr key={c.id}>
                  <td>{c.period}</td>
                  <td>{fmtDate(c.paid_on)}</td>
                  <td className="font-mono text-xs">
                    {c.challan_number} / BSR {c.bsr_code}
                  </td>
                  <td className="text-right tabular-nums">{moneyAlways(c.amount)}</td>
                  <td className="text-right tabular-nums">{moneyAlways(c.interest)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}

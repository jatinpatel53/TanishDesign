"use client";

import { useState } from "react";

import { moneyAlways } from "@/lib/accounting";
import { type ApiError, apiGet, apiPost, apiPut } from "@/lib/client";
import type {
  BooksPayment,
  BooksReconciliation,
  PlatformBooks,
} from "@/lib/platform";

type Props = {
  initial: PlatformBooks | null;
  report: (msg: string | null, e: ApiError | null) => void;
};

const todayIst = () =>
  new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

const POSTING: Record<BooksPayment["posting"], string> = {
  posted: "text-emerald-700",
  failed: "text-red-700",
  pending: "text-amber-700",
  not_posted: "text-slate-500",
};

function PaymentsTable({
  rows,
  empty,
}: {
  rows: BooksPayment[];
  empty: string;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>Paid</th>
            <th>Company</th>
            <th className="text-right">Amount</th>
            <th>Posting</th>
            <th>Invoice</th>
            <th>Reference</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={6} className="text-slate-500">
                {empty}
              </td>
            </tr>
          )}
          {rows.map((p) => (
            <tr key={p.payment_id}>
              <td className="whitespace-nowrap">
                {p.paid_at
                  ? new Date(p.paid_at).toLocaleDateString("en-IN")
                  : "—"}
              </td>
              <td>{p.company}</td>
              <td className="text-right tabular-nums">
                {p.currency_code === "INR"
                  ? moneyAlways(p.amount)
                  : `${p.currency_code} ${p.amount}`}
              </td>
              <td className={POSTING[p.posting]}>
                {p.posting.replace("_", " ")}
                {p.status === "refunded" && (
                  <span className="block text-xs text-slate-500">refunded</span>
                )}
                {p.error && (
                  <span className="block text-xs text-slate-500">
                    {p.error} ({p.attempts} {p.attempts === 1 ? "try" : "tries"}
                    )
                  </span>
                )}
              </td>
              <td className="font-mono text-xs">{p.invoice_number ?? "—"}</td>
              <td className="font-mono text-xs text-slate-500">
                {p.provider_payment_id}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function PlatformBooksPanel({ initial, report }: Props) {
  const [b, setB] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [cfg, setCfg] = useState({
    organization_id: initial?.organization_id ?? "",
    gst_rate: initial?.gst_rate ?? "",
    sac_code: initial?.sac_code ?? "",
  });
  const [through, setThrough] = useState(todayIst);
  const [payout, setPayout] = useState({
    payout_date: todayIst(),
    amount: "",
    fees: "",
    bank_account_id: "",
    reference: "",
  });
  const [recon, setRecon] = useState<BooksReconciliation | null>(null);

  async function reload() {
    const res = await apiGet<PlatformBooks>("/platform/books");
    if (res.ok) setB(res.data);
  }

  async function run<T>(
    call: Promise<{ ok: true; data: T } | { ok: false; error: ApiError }>,
    msg: (d: T) => string,
  ) {
    setBusy(true);
    const res = await call;
    setBusy(false);
    if (!res.ok) return report(null, res.error);
    await reload();
    setRecon(null);
    report(msg(res.data), null);
  }

  async function configure(e: React.FormEvent) {
    e.preventDefault();
    await run(
      apiPut<PlatformBooks>("/platform/books", cfg),
      (d) =>
        `Subscription payments will be posted to ${d.organization_name}'s books.`,
    );
  }

  async function recordPayout(e: React.FormEvent) {
    e.preventDefault();
    await run(
      apiPost<{ number: string }>("/platform/books/payouts", {
        ...payout,
        fees: payout.fees || "0",
        reference: payout.reference.trim() || null,
      }),
      (d) => `Payout recorded as journal ${d.number}.`,
    );
    setPayout((p) => ({ ...p, amount: "", fees: "", reference: "" }));
  }

  async function loadRecon() {
    setBusy(true);
    const res = await apiGet<BooksReconciliation>(
      "/platform/books/reconciliation",
    );
    setBusy(false);
    if (res.ok) setRecon(res.data);
    else report(null, res.error);
  }

  if (!b)
    return (
      <p className="alert-error">The platform books could not be loaded.</p>
    );

  return (
    <div className="space-y-5">
      <form onSubmit={configure} className="card card-body space-y-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">Your books</h2>
          <p className="text-sm text-slate-600">
            Choose the company in this app that keeps the platform&apos;s
            accounts. Every captured subscription payment is posted there as a
            GST invoice to the paying company and a receipt into a payment
            gateway clearing account. GST is carved out of the amount paid.
            Revenue sits in &ldquo;received in advance&rdquo; until the period
            it pays for is used.
          </p>
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="block">
            <span className="field-label">Company</span>
            <select
              className="input"
              required
              value={cfg.organization_id}
              onChange={(e) =>
                setCfg({ ...cfg, organization_id: e.target.value })
              }
            >
              <option value="">Choose…</option>
              {b.companies.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.legal_name} ({c.name})
                </option>
              ))}
            </select>
            {b.companies.length === 0 && (
              <span className="mt-1 block text-xs text-slate-500">
                Set up books for your own company first.
              </span>
            )}
          </label>
          <label className="block">
            <span className="field-label">GST rate on subscriptions (%)</span>
            <input
              className="input"
              required
              inputMode="decimal"
              value={cfg.gst_rate}
              onChange={(e) => setCfg({ ...cfg, gst_rate: e.target.value })}
            />
          </label>
          <label className="block">
            <span className="field-label">SAC code</span>
            <input
              className="input font-mono"
              required
              pattern="99[0-9]{4}"
              title="Six digits starting with 99"
              value={cfg.sac_code}
              onChange={(e) => setCfg({ ...cfg, sac_code: e.target.value })}
            />
          </label>
        </div>
        <div className="flex justify-end">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {b.configured ? "Save" : "Start posting"}
          </button>
        </div>
      </form>

      {b.configured && (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            {[
              ["Payments posted", String(b.posted)],
              ["Waiting or failed", `${b.pending} / ${b.failed}`],
              ["Received in advance", moneyAlways(b.deferred_balance)],
              ["Held by the gateway", moneyAlways(b.clearing_balance)],
            ].map(([k, v]) => (
              <div key={k} className="card card-body">
                <p className="text-xs uppercase tracking-wide text-slate-500">
                  {k}
                </p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-slate-900">
                  {v}
                </p>
              </div>
            ))}
          </div>

          <div className="card card-body flex flex-wrap items-end justify-between gap-3">
            <div className="min-w-0 text-sm text-slate-600">
              <p className="font-medium text-slate-900">Post payments</p>
              <p>
                Payments are posted as they arrive. Post again after unlocking a
                period or fixing what stopped a payment.
              </p>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy}
              onClick={() =>
                run(
                  apiPost<{ posted: number; failed: number }>(
                    "/platform/books/sync",
                  ),
                  (d) => `${d.posted} posted, ${d.failed} could not be posted.`,
                )
              }
            >
              Post now
            </button>
          </div>

          <div className="card card-body flex flex-wrap items-end justify-between gap-3">
            <div className="min-w-0 text-sm text-slate-600">
              <p className="font-medium text-slate-900">Recognise revenue</p>
              <p>
                Moves the revenue earned so far, day by day, from received in
                advance to Subscription income. Run it at each month end.
              </p>
            </div>
            <div className="flex items-end gap-2">
              <label className="block">
                <span className="field-label">Up to</span>
                <input
                  type="date"
                  className="input"
                  value={through}
                  max={todayIst()}
                  onChange={(e) => setThrough(e.target.value)}
                />
              </label>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy || !through}
                onClick={() =>
                  run(
                    apiPost<{ amount: string; invoices: number }>(
                      "/platform/books/recognise",
                      { through },
                    ),
                    (d) =>
                      Number(d.amount) === 0
                        ? "Nothing more to recognise up to that date."
                        : `${moneyAlways(d.amount)} recognised from ${d.invoices} invoices.`,
                  )
                }
              >
                Recognise
              </button>
            </div>
          </div>

          <form onSubmit={recordPayout} className="card card-body space-y-3">
            <div className="text-sm text-slate-600">
              <p className="font-medium text-slate-900">
                Record a gateway payout
              </p>
              <p>
                What the gateway paid into your bank, and the fees it kept
                (including GST on fees). The two together come out of the
                clearing account.
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-5">
              <label className="block">
                <span className="field-label">Date</span>
                <input
                  type="date"
                  className="input"
                  required
                  value={payout.payout_date}
                  onChange={(e) =>
                    setPayout({ ...payout, payout_date: e.target.value })
                  }
                />
              </label>
              <label className="block">
                <span className="field-label">Paid into bank</span>
                <input
                  className="input"
                  required
                  inputMode="decimal"
                  value={payout.amount}
                  onChange={(e) =>
                    setPayout({ ...payout, amount: e.target.value })
                  }
                />
              </label>
              <label className="block">
                <span className="field-label">Fees kept</span>
                <input
                  className="input"
                  inputMode="decimal"
                  value={payout.fees}
                  onChange={(e) =>
                    setPayout({ ...payout, fees: e.target.value })
                  }
                />
              </label>
              <label className="block">
                <span className="field-label">Bank account</span>
                <select
                  className="input"
                  required
                  value={payout.bank_account_id}
                  onChange={(e) =>
                    setPayout({ ...payout, bank_account_id: e.target.value })
                  }
                >
                  <option value="">Choose…</option>
                  {b.bank_accounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} {a.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="field-label">Payout reference</span>
                <input
                  className="input"
                  maxLength={80}
                  value={payout.reference}
                  onChange={(e) =>
                    setPayout({ ...payout, reference: e.target.value })
                  }
                />
              </label>
            </div>
            <div className="flex justify-end">
              <button type="submit" className="btn btn-primary" disabled={busy}>
                Record payout
              </button>
            </div>
          </form>

          <div className="card card-body space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0 text-sm text-slate-600">
                <p className="font-medium text-slate-900">Reconciliation</p>
                <p>
                  Payments and how each was posted, what could not be posted,
                  and refunds that need a credit note.
                </p>
              </div>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy}
                onClick={loadRecon}
              >
                Check now
              </button>
            </div>
            {recon && (
              <>
                <p className="text-sm text-slate-700">
                  Held by the gateway {moneyAlways(recon.clearing_balance)} ·
                  received in advance {moneyAlways(recon.deferred_balance)} ·
                  not yet recognised {moneyAlways(recon.unrecognised)}
                </p>
                {recon.failed.length > 0 && (
                  <section>
                    <h3 className="mb-1 text-sm font-semibold text-red-800">
                      Could not be posted
                    </h3>
                    <PaymentsTable rows={recon.failed} empty="" />
                  </section>
                )}
                {recon.refunds.length > 0 && (
                  <section>
                    <h3 className="mb-1 text-sm font-semibold text-amber-800">
                      Refunds: issue a credit note against the invoice in the
                      books company
                    </h3>
                    <PaymentsTable rows={recon.refunds} empty="" />
                  </section>
                )}
                {recon.foreign_currency.length > 0 && (
                  <section>
                    <h3 className="mb-1 text-sm font-semibold text-slate-800">
                      Foreign currency payments: post these by hand for now
                    </h3>
                    <PaymentsTable rows={recon.foreign_currency} empty="" />
                  </section>
                )}
                <section>
                  <h3 className="mb-1 text-sm font-semibold text-slate-800">
                    Recent payments
                  </h3>
                  <PaymentsTable rows={recon.recent} empty="No payments yet." />
                </section>
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}

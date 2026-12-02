"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { OrderBadge, OrderTimeline } from "@/components/market/OrderStatus";
import { apiPost, describeError } from "@/lib/client";
import { type SupplierOrder, inr, pct, qty } from "@/lib/market";

/** One order as the supplier sees it: its own prices, GST, withholdings and payout. */
export default function SupplierOrderView({ order: o, canSell }: { order: SupplierOrder; canSell: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<"decline" | "ship" | null>(null);
  const [text, setText] = useState("");

  async function act(path: string, body?: unknown) {
    setBusy(true);
    const res = await apiPost(`/market/supplier/orders/${o.id}/${path}`, body);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setError(null);
    setMode(null);
    setText("");
    router.refresh();
  }

  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <div className="space-y-5 lg:col-span-2">
        {error && <p role="alert" className="alert-error">{error}</p>}
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>#</th>
                <th>Product</th>
                <th className="text-right">Qty</th>
                <th className="text-right">Your price</th>
                <th>GST</th>
                <th className="text-right">Amount</th>
              </tr>
            </thead>
            <tbody>
              {o.lines.map((l) => (
                <tr key={l.line_no}>
                  <td>{l.line_no}</td>
                  <td>
                    <span className="font-medium text-slate-900">{l.description}</span>
                    {l.hsn_code && <span className="block text-xs text-slate-500">HSN {l.hsn_code}</span>}
                  </td>
                  <td className="text-right tabular-nums">{qty(l.quantity)}</td>
                  <td className="text-right tabular-nums">{inr(l.unit_price)}</td>
                  <td>{pct(l.gst_rate_bps)}</td>
                  <td className="text-right tabular-nums">{inr(l.goods_amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <dl className="space-y-1 border-t border-slate-100 px-6 py-4 text-sm">
            {[
              ["Goods, before GST", o.goods_amount],
              ["GST you invoice", o.goods_gst],
              ["GST TCS withheld (paid to government)", `-${o.tcs_amount}`],
              ["Income-tax TDS withheld (paid to government)", `-${o.tds_amount}`],
            ].map(([k, v]) => (
              <div key={k} className="flex justify-between">
                <dt className="text-slate-600">{k}</dt>
                <dd className="tabular-nums">{inr(v)}</dd>
              </div>
            ))}
            <div className="flex justify-between border-t border-slate-100 pt-2 font-semibold">
              <dt>Your payout</dt>
              <dd className="tabular-nums">{inr(o.payout_amount)}</dd>
            </div>
            {o.payout_note && <p className="pt-1 text-xs text-amber-700">{o.payout_note}</p>}
          </dl>
        </div>

        {canSell && o.status === "paid" && (
          <div className="card card-body space-y-3">
            <p className="text-sm text-slate-700">The buyer has paid. Accept the order if you can supply it at these prices, or decline and the buyer is refunded in full.</p>
            <div className="flex gap-2">
              <button type="button" disabled={busy} className="btn btn-primary" onClick={() => act("accept")}>Accept order</button>
              <button type="button" disabled={busy} className="btn btn-secondary" onClick={() => setMode("decline")}>Decline…</button>
            </div>
          </div>
        )}
        {canSell && o.status === "accepted" && mode !== "ship" && (
          <div className="card card-body flex flex-wrap items-center gap-2">
            <button type="button" className="btn btn-primary" onClick={() => setMode("ship")}>Mark as shipped…</button>
            <button type="button" className="btn btn-ghost" onClick={() => setMode("decline")}>Cannot supply? Decline…</button>
          </div>
        )}
        {mode && (
          <form
            className="card card-body space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              act(mode, mode === "ship" ? { note: text.trim() || null } : { reason: text.trim() });
            }}
          >
            <label className="field-label">
              {mode === "ship" ? "Shipment details (transporter, LR or docket number)" : "Why can you not supply this order?"}
              <textarea rows={2} required={mode === "decline"} maxLength={500} value={text} onChange={(e) => setText(e.target.value)} className="input" />
            </label>
            <div className="flex gap-2">
              <button type="submit" disabled={busy} className={`btn ${mode === "ship" ? "btn-primary" : "btn-danger"}`}>
                {mode === "ship" ? "Confirm shipment" : "Decline and refund the buyer"}
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => setMode(null)}>Back</button>
            </div>
          </form>
        )}
        {o.status === "disputed" && (
          <p className="card card-body text-sm text-red-800">
            The buyer reported a problem: “{o.dispute_note}”. Tanish Solar Design holds the payment while it is sorted out and will contact you.
          </p>
        )}
      </div>

      <aside className="space-y-5">
        <section className="card card-body space-y-2 text-sm">
          <div className="flex items-center justify-between">
            <h2 className="section-title">Status</h2>
            <OrderBadge status={o.status} side="supplier" />
          </div>
          <OrderTimeline t={o.timeline} />
          {o.cancel_reason && <p className="text-slate-600">{o.cancel_reason}</p>}
        </section>
        <section className="card card-body space-y-1 text-sm">
          <h2 className="section-title">Deliver to</h2>
          <p className="font-medium text-slate-900">{o.buyer.name}</p>
          <p className="whitespace-pre-line text-slate-700">{o.delivery_address}</p>
          <p className="text-slate-700">
            {o.contact_name} · <a className="link" href={`tel:${o.contact_phone}`}>{o.contact_phone}</a>
          </p>
          {o.buyer_note && <p className="pt-2 text-slate-600">Buyer&apos;s note: {o.buyer_note}</p>}
          {o.shipment_note && <p className="pt-2 text-slate-600">Shipment: {o.shipment_note}</p>}
        </section>
      </aside>
    </div>
  );
}

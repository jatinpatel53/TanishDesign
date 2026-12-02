"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { OrderBadge, OrderTimeline } from "@/components/market/OrderStatus";
import { apiPost, describeError } from "@/lib/client";
import { type BuyerOrder, inr, pct, qty, when } from "@/lib/market";

/** One marketplace order as the company sees it: one price per line, GST and the total. */
export default function BuyerOrderView({ order: o, canBuy, canReceive }: { order: BuyerOrder; canBuy: boolean; canReceive: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<"cancel" | "dispute" | null>(null);
  const [text, setText] = useState("");

  async function act(path: string, body?: unknown) {
    setBusy(true);
    const res = await apiPost(`/market/orders/${o.id}/${path}`, body);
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

        {o.status === "awaiting_payment" && (
          <section className="card card-body space-y-3 border-amber-200 bg-amber-50/40">
            <p className="text-sm text-slate-800">
              Pay <strong>{inr(o.total)}</strong> to place this order with {o.supplier.name}. The payment link works until {when(o.payment_expires_at)}.
              Tanish Solar Design holds the money and pays the supplier only after you confirm delivery.
            </p>
            {canBuy && (
              <div className="flex flex-wrap gap-2">
                {o.payment_url && !o.test_mode && (
                  <a href={o.payment_url} className="btn btn-primary">
                    Pay securely with Razorpay
                  </a>
                )}
                {o.test_mode && (
                  <>
                    <button type="button" disabled={busy} className="btn btn-primary" onClick={() => act("test-pay", { outcome: "paid" })}>
                      Simulate payment (test mode)
                    </button>
                    <button type="button" disabled={busy} className="btn btn-ghost" onClick={() => act("test-pay", { outcome: "expired" })}>
                      Simulate expired link
                    </button>
                  </>
                )}
                <button type="button" disabled={busy} className="btn btn-ghost" onClick={() => setMode("cancel")}>
                  Cancel order
                </button>
              </div>
            )}
          </section>
        )}

        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>#</th>
                <th>Product</th>
                <th className="text-right">Qty</th>
                <th className="text-right">Price</th>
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
                  <td className="text-right tabular-nums">{inr(l.price)}</td>
                  <td>{pct(l.gst_rate_bps)}</td>
                  <td className="text-right tabular-nums">{inr(l.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <dl className="space-y-1 border-t border-slate-100 px-6 py-4 text-sm">
            <div className="flex justify-between">
              <dt className="text-slate-600">Subtotal</dt>
              <dd className="tabular-nums">{inr(o.subtotal)}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-slate-600">GST</dt>
              <dd className="tabular-nums">{inr(o.gst)}</dd>
            </div>
            <div className="flex justify-between border-t border-slate-100 pt-2 font-semibold">
              <dt>Total</dt>
              <dd className="tabular-nums">{inr(o.total)}</dd>
            </div>
          </dl>
        </div>

        {canBuy && o.status === "paid" && mode === null && (
          <div className="card card-body flex flex-wrap items-center gap-3 text-sm">
            <span className="flex-1 text-slate-700">Waiting for {o.supplier.name} to accept. You can still cancel for a full refund.</span>
            <button type="button" className="btn btn-ghost" onClick={() => setMode("cancel")}>Cancel and refund</button>
          </div>
        )}
        {canReceive && (o.status === "shipped" || o.status === "accepted") && mode === null && (
          <div className="card card-body space-y-3">
            {o.status === "shipped" ? (
              <p className="text-sm text-slate-700">
                Has everything arrived in good condition? Confirming releases the payment to the supplier. If you do nothing, it is released automatically a few days after shipping.
              </p>
            ) : (
              <p className="text-sm text-slate-700">The supplier accepted your order and is preparing it.</p>
            )}
            <div className="flex flex-wrap gap-2">
              {o.status === "shipped" && (
                <button type="button" disabled={busy} className="btn btn-primary" onClick={() => act("confirm-delivery")}>
                  Confirm delivery
                </button>
              )}
              <button type="button" className="btn btn-secondary" onClick={() => setMode("dispute")}>
                Report a problem…
              </button>
            </div>
          </div>
        )}
        {o.status === "disputed" && (
          <div className="card card-body space-y-3 text-sm">
            <p className="text-red-800">You reported: “{o.dispute_note}”. Tanish Solar Design holds the payment and will contact you and the supplier.</p>
            {canReceive && (
              <button type="button" disabled={busy} className="btn btn-secondary self-start" onClick={() => act("confirm-delivery")}>
                Problem solved: confirm delivery
              </button>
            )}
          </div>
        )}
        {mode && (
          <form
            className="card card-body space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              act(mode, mode === "cancel" ? { reason: text.trim() } : { note: text.trim() });
            }}
          >
            <label className="field-label">
              {mode === "cancel" ? "Why are you cancelling?" : "What is wrong? (missing, damaged, wrong item, not shipped…)"}
              <textarea rows={2} required maxLength={mode === "cancel" ? 500 : 1000} value={text} onChange={(e) => setText(e.target.value)} className="input" />
            </label>
            <div className="flex gap-2">
              <button type="submit" disabled={busy} className="btn btn-danger">
                {mode === "cancel" ? "Cancel order" : "Report problem and hold payment"}
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => setMode(null)}>Back</button>
            </div>
          </form>
        )}
      </div>

      <aside className="space-y-5">
        <section className="card card-body space-y-2 text-sm">
          <div className="flex items-center justify-between">
            <h2 className="section-title">Status</h2>
            <OrderBadge status={o.status} />
          </div>
          <OrderTimeline t={o.timeline} />
          {o.cancel_reason && <p className="text-slate-600">{o.cancel_reason}</p>}
          {o.shipment_note && <p className="text-slate-600">Shipment: {o.shipment_note}</p>}
        </section>
        <section className="card card-body space-y-1 text-sm">
          <h2 className="section-title">Delivery</h2>
          <p className="whitespace-pre-line text-slate-700">{o.delivery_address}</p>
          <p className="text-slate-700">{o.contact_name} · {o.contact_phone}</p>
          {o.buyer_note && <p className="pt-2 text-slate-600">Your note: {o.buyer_note}</p>}
        </section>
      </aside>
    </div>
  );
}

"use client";

import { Fragment, useState } from "react";

import { OrderBadge } from "@/components/market/OrderStatus";
import StatCard from "@/components/ui/StatCard";
import { type ApiError, apiCall, apiGet, apiPost } from "@/lib/client";
import { type MarketSettings, type MarketSummary, ORDER_LABEL, type OrderStatus, type PlatformOrder, day, inr, pct, qty } from "@/lib/market";

type Report = (msg: string | null, e: ApiError | null) => void;
const pctInput = (bps: number) => String(bps / 100);
const toBps = (v: string) => Math.round(Number(v) * 100);

/** The platform owner's view of the marketplace: money, the margin settings, and every order
 *  with the full split (what the company paid, the margin, withholdings, the supplier's payout). */
export default function MarketAdminPanel({
  summary,
  settings,
  orders: initialOrders,
  report,
}: {
  summary: MarketSummary | null;
  settings: MarketSettings | null;
  orders: PlatformOrder[];
  report: Report;
}) {
  const [orders, setOrders] = useState(initialOrders);
  const [filter, setFilter] = useState<OrderStatus | "">("");
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [refundFor, setRefundFor] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [s, setS] = useState(
    settings && {
      commission: pctInput(settings.commission_bps),
      fee_gst: pctInput(settings.fee_gst_bps),
      tcs: pctInput(settings.gst_tcs_bps),
      tds: pctInput(settings.income_tax_tds_bps),
      days: String(settings.auto_release_days),
    },
  );

  async function reload(st: OrderStatus | "") {
    setFilter(st);
    const res = await apiGet<PlatformOrder[]>(`/platform/market/orders${st ? `?status=${st}` : ""}`);
    if (res.ok) setOrders(res.data);
    else report(null, res.error);
  }
  const replace = (o: PlatformOrder) => setOrders((all) => all.map((x) => (x.id === o.id ? o : x)));

  async function saveSettings(e: React.FormEvent) {
    e.preventDefault();
    if (!s) return;
    setBusy(true);
    const res = await apiCall<MarketSettings>("PUT", "/platform/market/settings", {
      commission_bps: toBps(s.commission),
      fee_gst_bps: toBps(s.fee_gst),
      gst_tcs_bps: toBps(s.tcs),
      income_tax_tds_bps: toBps(s.tds),
      auto_release_days: Number(s.days),
    });
    setBusy(false);
    report(res.ok ? `Saved. New orders use a ${pct(res.data.commission_bps)} margin; existing orders keep theirs.` : null, res.ok ? null : res.error);
  }

  async function act(o: PlatformOrder, what: "release" | "refund") {
    setBusy(true);
    const res = await apiPost<PlatformOrder>(`/platform/market/orders/${o.id}/${what}`, what === "refund" ? { reason: reason.trim() } : undefined);
    setBusy(false);
    if (!res.ok) return report(null, res.error);
    replace(res.data);
    setRefundFor(null);
    setReason("");
    report(
      what === "refund"
        ? `MO-${o.number} refunded to ${o.buyer.name}.`
        : res.data.status === "settled"
          ? `MO-${o.number}: ${inr(o.payout_amount)} sent to ${o.supplier.name}.`
          : `MO-${o.number}: payout not sent yet. ${res.data.settle_error ?? ""}`,
      null,
    );
  }

  return (
    <div className="space-y-6">
      {summary && (
        <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="Your margin, last 30 days" value={inr(summary.margin_30d)} icon="star" tone="sun" hint={`+ ${inr(summary.fee_gst_30d)} GST on it to pay`} />
          <StatCard label="Sales, last 30 days" value={inr(summary.sales_30d)} icon="cart" hint={`TCS/TDS withheld: ${inr(summary.withheld_30d)}`} />
          <StatCard label="Held for suppliers" value={inr(summary.held_for_suppliers)} icon="shield" hint={summary.payouts_failing ? `${summary.payouts_failing} payouts failing` : "Paid out on delivery"} tone={summary.payouts_failing ? "sun" : "brand"} />
          <StatCard label="Suppliers" value={summary.suppliers_approved} icon="truck" hint={`${summary.suppliers_pending} waiting for approval · ${summary.active_listings} listings · ${summary.open_rfqs} open RFQs`} />
        </section>
      )}

      {s && (
        <form onSubmit={saveSettings} className="card card-body space-y-3">
          <h2 className="section-title">Margin and withholding</h2>
          <p className="text-sm text-slate-600">
            Your margin is added to every supplier price; companies see one price. Suppliers pay no fee. Withholding rates are what Indian law asks an
            e-commerce operator to deduct (GST TCS, section 52; income-tax TDS, section 194-O). Confirm the rates with your CA.
          </p>
          <fieldset disabled={busy} className="grid gap-3 sm:grid-cols-5">
            {(
              [
                ["commission", "Your margin %"],
                ["fee_gst", "GST on your margin %"],
                ["tcs", "GST TCS %"],
                ["tds", "Income-tax TDS %"],
                ["days", "Auto-release after (days)"],
              ] as const
            ).map(([k, label]) => (
              <label key={k} className="field-label">
                {label}
                <input required inputMode="decimal" value={s[k]} onChange={(e) => setS({ ...s, [k]: e.target.value })} className="input" />
              </label>
            ))}
          </fieldset>
          <button type="submit" disabled={busy} className="btn btn-primary self-start">Save</button>
        </form>
      )}

      <section className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="section-title mr-2">Orders</h2>
          {(["", "awaiting_payment", "paid", "shipped", "disputed", "delivered", "settled", "refunded"] as const).map((st) => (
            <button key={st || "all"} type="button" onClick={() => reload(st)} className={`btn btn-sm ${filter === st ? "btn-primary" : "btn-secondary"}`}>
              {st ? ORDER_LABEL[st] : "All"}
            </button>
          ))}
        </div>
        {orders.length === 0 ? (
          <p className="card card-body text-sm text-slate-500">No orders here.</p>
        ) : (
          <div className="card overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Order</th>
                  <th>Company → supplier</th>
                  <th className="text-right">Paid by company</th>
                  <th className="text-right">Margin</th>
                  <th className="text-right">Supplier payout</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <Fragment key={o.id}>
                    <tr className="cursor-pointer" onClick={() => setOpen(open === o.id ? null : o.id)}>
                      <td className="font-medium">
                        MO-{o.number}
                        <span className="block text-xs text-slate-500">{day(o.timeline.created_at)}</span>
                      </td>
                      <td>
                        {o.buyer.name} → {o.supplier.name}
                      </td>
                      <td className="text-right tabular-nums">{inr(o.total_amount)}</td>
                      <td className="text-right tabular-nums">{inr(o.fee_amount)}</td>
                      <td className="text-right tabular-nums">{inr(o.payout_amount)}</td>
                      <td>
                        <OrderBadge status={o.status} />
                        {o.settle_error && <span className="block text-xs text-amber-700">{o.settle_error}</span>}
                      </td>
                    </tr>
                    {open === o.id && (
                      <tr>
                        <td colSpan={6} className="bg-slate-50">
                          <div className="grid gap-4 p-2 text-sm md:grid-cols-2">
                            <ul className="space-y-1">
                              {o.lines.map((l) => (
                                <li key={l.line_no}>
                                  {qty(l.quantity)} × {l.description} at {inr(l.unit_price)} ({pct(l.gst_rate_bps)} GST) = {inr(l.goods_amount)}, margin {inr(l.fee_amount)}
                                </li>
                              ))}
                            </ul>
                            <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5">
                              <dt>Goods</dt><dd className="text-right tabular-nums">{inr(o.goods_amount)}</dd>
                              <dt>GST on goods</dt><dd className="text-right tabular-nums">{inr(o.goods_gst)}</dd>
                              <dt>Margin ({pct(o.commission_bps)})</dt><dd className="text-right tabular-nums">{inr(o.fee_amount)}</dd>
                              <dt>GST on margin</dt><dd className="text-right tabular-nums">{inr(o.fee_gst)}</dd>
                              <dt className="font-semibold">Company paid</dt><dd className="text-right font-semibold tabular-nums">{inr(o.total_amount)}</dd>
                              <dt>GST TCS ({pct(o.gst_tcs_bps)})</dt><dd className="text-right tabular-nums">{inr(o.tcs_amount)}</dd>
                              <dt>Income-tax TDS ({pct(o.income_tax_tds_bps)})</dt><dd className="text-right tabular-nums">{inr(o.tds_amount)}</dd>
                              <dt className="font-semibold">Supplier payout</dt><dd className="text-right font-semibold tabular-nums">{inr(o.payout_amount)}</dd>
                              <dt>Payment / transfer / refund</dt>
                              <dd className="break-all text-right font-mono text-xs">{[o.payment_id, o.transfer_id, o.refund_id].filter(Boolean).join(" · ") || "—"}</dd>
                            </dl>
                            {o.dispute_note && <p className="text-red-800 md:col-span-2">Problem reported: {o.dispute_note}</p>}
                            <div className="flex flex-wrap gap-2 md:col-span-2" onClick={(e) => e.stopPropagation()}>
                              {(o.status === "disputed" || o.status === "delivered") && (
                                <button type="button" disabled={busy} className="btn btn-primary btn-sm" onClick={() => act(o, "release")}>
                                  {o.status === "disputed" ? "Close dispute: pay supplier" : "Retry payout"}
                                </button>
                              )}
                              {["paid", "accepted", "shipped", "disputed", "delivered"].includes(o.status) && !o.transfer_id && (
                                <button type="button" className="btn btn-secondary btn-sm" onClick={() => setRefundFor(o.id)}>
                                  Refund company…
                                </button>
                              )}
                            </div>
                            {refundFor === o.id && (
                              <form
                                className="flex flex-wrap gap-2 md:col-span-2"
                                onClick={(e) => e.stopPropagation()}
                                onSubmit={(e) => {
                                  e.preventDefault();
                                  act(o, "refund");
                                }}
                              >
                                <input required maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} className="input min-w-64 flex-1" placeholder="Reason (shown to both)" />
                                <button type="submit" disabled={busy} className="btn btn-danger btn-sm">Refund {inr(o.total_amount)}</button>
                              </form>
                            )}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

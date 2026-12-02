"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import DeliveryFields, { type Delivery, deliveryBody, emptyDelivery } from "@/components/market/DeliveryFields";
import { apiPost, describeError } from "@/lib/client";
import { type BuyerOrder, type BuyerRfqDetail, day, inr, qty } from "@/lib/market";

/** Proposals side by side, at the company's prices. Accepting one turns it into an order. */
export default function RfqCompare({ rfq, canBuy }: { rfq: BuyerRfqDetail; canBuy: boolean }) {
  const router = useRouter();
  const [accepting, setAccepting] = useState<string | null>(null);
  const [delivery, setDelivery] = useState<Delivery>({ ...emptyDelivery, delivery_address: rfq.delivery_location });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const live = rfq.proposals.filter((p) => p.status !== "withdrawn");
  const best = live.filter((p) => p.status === "submitted" && p.lines.length === rfq.lines.length).sort((a, b) => Number(a.total) - Number(b.total))[0];

  async function accept(id: string) {
    setBusy(true);
    const res = await apiPost<BuyerOrder>(`/market/proposals/${id}/accept`, deliveryBody(delivery));
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    router.push(`/app/market/orders/${res.data.id}`);
  }

  async function end(action: "close" | "cancel") {
    setBusy(true);
    const res = await apiPost(`/market/rfqs/${rfq.id}/${action}`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    router.refresh();
  }

  return (
    <div className="space-y-5">
      {error && <p role="alert" className="alert-error">{error}</p>}
      {live.length === 0 ? (
        <p className="card card-body text-sm text-slate-600">
          No proposals yet. {rfq.invited} supplier{rfq.invited === 1 ? " was" : "s were"} invited; answers arrive until {day(rfq.closes_at)}.
        </p>
      ) : (
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Product</th>
                <th className="text-right">Qty</th>
                {live.map((p) => (
                  <th key={p.id} className="text-right">
                    {p.supplier.name}
                    {best?.id === p.id && <span className="ml-1 rounded-full bg-emerald-50 px-1.5 text-[10px] text-emerald-700">lowest</span>}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rfq.lines.map((l) => (
                <tr key={l.id}>
                  <td className="font-medium text-slate-900">{l.product.description}</td>
                  <td className="text-right tabular-nums">{qty(l.quantity)}</td>
                  {live.map((p) => {
                    const pl = p.lines.find((x) => x.rfq_line_id === l.id);
                    return (
                      <td key={p.id} className="text-right tabular-nums">
                        {pl ? (
                          <>
                            {inr(pl.price)}
                            <span className="block text-xs text-slate-500">{inr(pl.amount)}</span>
                          </>
                        ) : (
                          <span className="text-slate-400">not quoted</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
            <tfoot>
              {(["subtotal", "gst", "total"] as const).map((k) => (
                <tr key={k}>
                  <td colSpan={2} className={`text-right ${k === "total" ? "font-semibold" : "text-slate-600"}`}>
                    {k === "subtotal" ? "Subtotal" : k === "gst" ? "GST" : "Total"}
                  </td>
                  {live.map((p) => (
                    <td key={p.id} className={`text-right tabular-nums ${k === "total" ? "font-semibold" : ""}`}>{inr(p[k])}</td>
                  ))}
                </tr>
              ))}
              <tr>
                <td colSpan={2} className="text-right text-slate-600">Terms</td>
                {live.map((p) => (
                  <td key={p.id} className="text-right text-xs text-slate-600">
                    Valid until {day(p.valid_until)}
                    {p.lead_time_days !== null && <span className="block">Dispatch in {p.lead_time_days} days</span>}
                    {p.note && <span className="block">{p.note}</span>}
                  </td>
                ))}
              </tr>
              <tr>
                <td colSpan={2} />
                {live.map((p) => (
                  <td key={p.id} className="text-right">
                    {p.order_id ? (
                      <Link href={`/app/market/orders/${p.order_id}`} className="link text-sm">View order</Link>
                    ) : p.status === "submitted" && canBuy && rfq.status !== "cancelled" ? (
                      <button type="button" className="btn btn-primary btn-sm" onClick={() => setAccepting(p.id)}>
                        Accept…
                      </button>
                    ) : (
                      <span className="text-xs text-slate-500">{p.status}</span>
                    )}
                  </td>
                ))}
              </tr>
            </tfoot>
          </table>
        </div>
      )}

      {accepting && (
        <form
          className="card card-body space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            accept(accepting);
          }}
        >
          <h2 className="section-title">Order from {live.find((p) => p.id === accepting)?.supplier.name}</h2>
          <DeliveryFields value={delivery} onChange={setDelivery} />
          <div className="flex gap-2">
            <button type="submit" disabled={busy} className="btn btn-primary">{busy ? "Placing order…" : "Place order and pay"}</button>
            <button type="button" className="btn btn-ghost" onClick={() => setAccepting(null)}>Back</button>
          </div>
          <p className="text-xs text-slate-500">You can order other lines from another supplier afterwards. Each order is paid separately.</p>
        </form>
      )}

      {canBuy && (rfq.status === "open" || rfq.status === "awarded") && (
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy} className="btn btn-secondary" onClick={() => end("close")}>
            {rfq.status === "awarded" ? "Finish: tell the other suppliers" : "Stop taking proposals"}
          </button>
          {rfq.status === "open" && (
            <button type="button" disabled={busy} className="btn btn-ghost" onClick={() => end("cancel")}>
              Cancel request
            </button>
          )}
        </div>
      )}
    </div>
  );
}

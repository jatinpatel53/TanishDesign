"use client";

import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import DeliveryFields, { type Delivery, deliveryBody, emptyDelivery } from "@/components/market/DeliveryFields";
import EmptyState from "@/components/ui/EmptyState";
import Icon from "@/components/ui/Icon";
import { apiGet, apiPost, describeError } from "@/lib/client";
import { type BuyerListing, type BuyerOrder, type ListingPage, inr, pct, qty } from "@/lib/market";

type CartLine = { listing: BuyerListing; quantity: string };

/** Browse supplier offers at one final price each, and order from one supplier at a time. */
export default function Marketplace({ initial, canBuy }: { initial: ListingPage; canBuy: boolean }) {
  const router = useRouter();
  const [page, setPage] = useState(initial);
  const [q, setQ] = useState("");
  const [cart, setCart] = useState<Record<string, CartLine>>({});
  const [checkout, setCheckout] = useState<string | null>(null); // supplier id
  const [delivery, setDelivery] = useState<Delivery>(emptyDelivery);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load(offset = 0) {
    const res = await apiGet<ListingPage>(`/market/listings?limit=50&offset=${offset}${q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ""}`);
    if (!res.ok) return setError(describeError(res.error));
    setPage(offset === 0 ? res.data : { items: [...page.items, ...res.data.items], next_offset: res.data.next_offset });
  }

  const bySupplier = useMemo(() => {
    const g: Record<string, { name: string; lines: CartLine[] }> = {};
    for (const line of Object.values(cart)) {
      const s = line.listing.supplier;
      (g[s.id] ??= { name: s.name, lines: [] }).lines.push(line);
    }
    return g;
  }, [cart]);

  const add = (x: BuyerListing) => setCart({ ...cart, [x.id]: { listing: x, quantity: cart[x.id]?.quantity ?? x.min_order_qty } });
  const remove = (id: string) => {
    const next = { ...cart };
    delete next[id];
    setCart(next);
  };

  async function place(supplierId: string) {
    const lines = bySupplier[supplierId].lines;
    setBusy(true);
    const res = await apiPost<BuyerOrder>("/market/orders", {
      supplier_id: supplierId,
      items: lines.map((l) => ({ listing_id: l.listing.id, quantity: l.quantity.trim() })),
      ...deliveryBody(delivery),
    });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    router.push(`/app/market/orders/${res.data.id}`);
  }

  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            load(0);
          }}
        >
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search brand, model or supplier" className="input flex-1" aria-label="Search" />
          <button className="btn btn-secondary" type="submit">
            <Icon name="search" className="h-4 w-4" /> Search
          </button>
        </form>
        {error && <p role="alert" className="alert-error">{error}</p>}
        {page.items.length === 0 ? (
          <EmptyState icon="cart" title="No offers found">
            Approved suppliers&apos; products appear here. You can also send a quote request to all suppliers.
          </EmptyState>
        ) : (
          <ul className="space-y-3">
            {page.items.map((x) => (
              <li key={x.id} className="card card-body flex flex-wrap items-center gap-4">
                <div className="min-w-0 flex-1">
                  <p className="font-semibold text-slate-900">{x.product.description}</p>
                  <p className="text-sm text-slate-600">
                    {x.supplier.name}
                    {x.lead_time_days !== null && ` · dispatch in ${x.lead_time_days} days`}
                    {x.stock_qty !== null && ` · ${qty(x.stock_qty)} in stock`}
                  </p>
                  <p className="text-xs text-slate-500">
                    Minimum order {qty(x.min_order_qty)}
                    {x.product.hsn_code && ` · HSN ${x.product.hsn_code}`}
                    {x.note && ` · ${x.note}`}
                  </p>
                </div>
                <div className="text-right">
                  <p className="text-lg font-semibold tabular-nums text-slate-900">{inr(x.price)}</p>
                  <p className="text-xs text-slate-500">per unit + {pct(x.gst_rate_bps)} GST</p>
                </div>
                {canBuy && (
                  <button type="button" className="btn btn-secondary" onClick={() => add(x)} disabled={!!cart[x.id]}>
                    {cart[x.id] ? "In order" : "Add to order"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {page.next_offset !== null && (
          <button type="button" className="btn btn-ghost" onClick={() => load(page.next_offset ?? 0)}>
            Show more
          </button>
        )}
      </div>

      <aside className="space-y-4">
        <h2 className="section-title">Your order</h2>
        {Object.keys(bySupplier).length === 0 && <p className="card card-body text-sm text-slate-500">{canBuy ? "Add products to start an order. Each supplier is a separate order and payment." : "Only owners, admins and procurement can order."}</p>}
        {Object.entries(bySupplier).map(([sid, g]) => {
          const subtotal = g.lines.reduce((s, l) => s + Number(l.listing.price) * Number(l.quantity || 0), 0);
          return (
            <section key={sid} className="card card-body space-y-3">
              <p className="font-semibold text-slate-900">{g.name}</p>
              <ul className="space-y-2">
                {g.lines.map((l) => (
                  <li key={l.listing.id} className="flex items-center gap-2 text-sm">
                    <span className="min-w-0 flex-1 truncate">{l.listing.product.description}</span>
                    <input
                      aria-label="Quantity"
                      inputMode="decimal"
                      value={l.quantity}
                      onChange={(e) => setCart({ ...cart, [l.listing.id]: { ...l, quantity: e.target.value } })}
                      className="input w-20 text-right"
                    />
                    <button type="button" aria-label="Remove" className="btn btn-ghost btn-sm" onClick={() => remove(l.listing.id)}>
                      <Icon name="close" className="h-4 w-4" />
                    </button>
                  </li>
                ))}
              </ul>
              <p className="flex justify-between text-sm">
                <span className="text-slate-600">Before GST (about)</span>
                <span className="font-semibold tabular-nums">{inr(subtotal)}</span>
              </p>
              {checkout === sid ? (
                <form
                  className="space-y-3"
                  onSubmit={(e) => {
                    e.preventDefault();
                    place(sid);
                  }}
                >
                  <DeliveryFields value={delivery} onChange={setDelivery} />
                  <button type="submit" disabled={busy} className="btn btn-primary w-full">
                    {busy ? "Placing order…" : "Place order and pay"}
                  </button>
                  <p className="text-xs text-slate-500">
                    You pay Tanish Solar Design securely through Razorpay. We hold the payment and release it to the supplier only after you confirm delivery.
                  </p>
                </form>
              ) : (
                <button type="button" className="btn btn-primary w-full" onClick={() => setCheckout(sid)}>
                  Checkout with {g.name}
                </button>
              )}
            </section>
          );
        })}
      </aside>
    </div>
  );
}

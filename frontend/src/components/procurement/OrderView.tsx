"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { OrderBadge } from "@/components/procurement/StatusBadge";
import { apiPost, describeError } from "@/lib/client";
import { KIND_LABEL, type Movement, UNIT_LABEL, type Warehouse, newKey, qty } from "@/lib/inventory";
import { type PurchaseOrder, day, money, unitPrice } from "@/lib/procurement";

type Props = { order: PurchaseOrder; warehouses: Warehouse[]; canBuy: boolean; canReceive: boolean };

function ReceiveForm({ order, warehouses, onDone }: { order: PurchaseOrder; warehouses: Warehouse[]; onDone: (msg: string | null, err: string | null) => void }) {
  const open = order.lines.filter((l) => Number(l.outstanding) > 0);
  const [amounts, setAmounts] = useState<Record<string, string>>(Object.fromEntries(open.map((l) => [l.id, String(Number(l.outstanding))])));
  const [wh, setWh] = useState(warehouses.some((w) => w.id === order.warehouse_id) ? order.warehouse_id : (warehouses[0]?.id ?? ""));
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState(newKey);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const lines = open.filter((l) => Number(amounts[l.id]) > 0).map((l) => ({ line_id: l.id, quantity: amounts[l.id].trim() }));
    if (lines.length === 0) return onDone(null, "Enter what arrived on at least one line.");
    setBusy(true);
    const res = await apiPost<PurchaseOrder>(`/procurement/orders/${order.id}/receive`, {
      warehouse_id: wh,
      reference: reference.trim() || null,
      note: note.trim() || null,
      lines,
      idempotency_key: key,
    });
    setBusy(false);
    if (!res.ok) return onDone(null, describeError(res.error));
    setKey(newKey());
    onDone(res.data.status === "received" ? "Everything on the order has arrived. Stock updated." : "Delivery recorded. Stock updated.", null);
  }

  return (
    <form onSubmit={submit} className="space-y-4" aria-label="Receive a delivery">
      <div>
        <h2 className="text-base font-semibold text-slate-900">Receive a delivery</h2>
        <p className="text-sm text-slate-500">Enter what actually arrived. Each line is posted to the stock ledger at the order price.</p>
      </div>
      <fieldset disabled={busy} className="space-y-3">
        {open.map((l) => (
          <label key={l.id} className="grid gap-2 sm:grid-cols-[1fr_9rem] sm:items-center">
            <span className="text-sm text-slate-700">
              {l.item_name}
              <span className="block text-xs text-slate-500">
                {qty(l.outstanding)} {UNIT_LABEL[l.unit_code] ?? l.unit_code} still to come
              </span>
            </span>
            <input value={amounts[l.id]} onChange={(e) => setAmounts({ ...amounts, [l.id]: e.target.value })} inputMode="decimal" pattern="\d+(\.\d{1,3})?" aria-label={`Quantity received of ${l.item_name}`} className="input mt-0" />
          </label>
        ))}
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="field-label">
            Into
            <select value={wh} onChange={(e) => setWh(e.target.value)} className="input">
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.code} · {w.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field-label">
            Delivery note / GRN <span className="font-normal text-slate-500">(optional)</span>
            <input value={reference} onChange={(e) => setReference(e.target.value)} maxLength={120} placeholder={order.code} className="input" />
          </label>
          <label className="field-label">
            Note <span className="font-normal text-slate-500">(optional)</span>
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} className="input" />
          </label>
        </div>
      </fieldset>
      <button type="submit" className="btn btn-primary" disabled={busy || warehouses.length === 0}>
        {busy ? "Posting…" : "Post to stock"}
      </button>
    </form>
  );
}

export default function OrderView({ order: o, warehouses, canBuy, canReceive }: Props) {
  const router = useRouter();
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [closing, setClosing] = useState<"cancel" | "close" | null>(null);
  const [reason, setReason] = useState("");

  async function act(path: string, body: unknown, msg: string) {
    setBusy(true);
    const res = await apiPost<PurchaseOrder>(path, body);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setError(null);
    setNotice(msg);
    setClosing(null);
    setReason("");
    router.refresh();
  }

  const receiving = canReceive && ["issued", "partially_received"].includes(o.status);

  return (
    <div className="space-y-6">
      {notice && <p role="status" className="alert-success">{notice}</p>}
      {error && <p role="alert" className="alert-error">{error}</p>}

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
        <section className="card overflow-hidden" aria-labelledby="lines">
          <div className="flex flex-wrap items-center justify-between gap-2 px-5 pt-5 sm:px-6">
            <h2 id="lines" className="text-base font-semibold text-slate-900">
              Order lines
            </h2>
            <OrderBadge status={o.status} />
          </div>
          <div className="mt-3 overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th className="text-right">Ordered</th>
                  <th className="text-right">Unit price</th>
                  <th className="text-right">Amount</th>
                  <th className="text-right">Received</th>
                </tr>
              </thead>
              <tbody>
                {o.lines.map((l) => {
                  const unit = UNIT_LABEL[l.unit_code] ?? l.unit_code;
                  const done = Number(l.outstanding) === 0;
                  return (
                    <tr key={l.id}>
                      <td>
                        <Link href={`/app/inventory/${l.item_id}`} className="link font-medium">
                          {l.item_name}
                        </Link>
                        <span className="block text-xs text-slate-500">{l.item_sku}</span>
                      </td>
                      <td className="text-right tabular-nums">
                        {qty(l.quantity)} {unit}
                      </td>
                      <td className="text-right tabular-nums">{unitPrice(l.unit_price, o.currency_code)}</td>
                      <td className="text-right tabular-nums">{money(l.line_total, o.currency_code)}</td>
                      <td className={`text-right tabular-nums ${done ? "text-emerald-700" : ""}`}>{qty(l.received_quantity)}</td>
                    </tr>
                  );
                })}
                <tr className="bg-slate-50 font-medium">
                  <td colSpan={3}>Total before tax</td>
                  <td className="text-right tabular-nums">{money(o.total, o.currency_code)}</td>
                  <td className="text-right tabular-nums">{o.received_percent}%</td>
                </tr>
              </tbody>
            </table>
          </div>
          {o.notes && <p className="border-t border-slate-100 px-5 py-3 text-sm text-slate-600 sm:px-6">{o.notes}</p>}
        </section>

        <aside className="card card-body space-y-4 text-sm" aria-label="Order details">
          <dl className="space-y-2">
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500">Supplier</dt>
              <dd className="text-right font-medium">{o.supplier_name}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500">Deliver to</dt>
              <dd className="text-right">
                {o.warehouse_code} · {o.warehouse_name}
              </dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500">Expected</dt>
              <dd>{day(o.expected_date)}</dd>
            </div>
            {o.request_id && (
              <div className="flex justify-between gap-3">
                <dt className="text-slate-500">From request</dt>
                <dd>
                  <Link href={`/app/purchasing/requests/${o.request_id}`} className="link">
                    {o.request_code}
                  </Link>
                </dd>
              </div>
            )}
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500">Created by</dt>
              <dd className="text-right">{o.created_by_name}</dd>
            </div>
            {o.issued_at && (
              <div className="flex justify-between gap-3">
                <dt className="text-slate-500">Issued</dt>
                <dd>{day(o.issued_at)}</dd>
              </div>
            )}
          </dl>
          {o.close_note && <p className="rounded-lg bg-slate-50 px-3 py-2 text-slate-700">“{o.close_note}”</p>}

          {canBuy && o.status === "draft" && (
            <div className="space-y-2 border-t border-slate-100 pt-4">
              <p className="text-slate-500">Check the lines, then issue the order once it has been sent to the supplier. Issued orders can no longer be edited.</p>
              <button type="button" className="btn btn-primary w-full" disabled={busy} onClick={() => act(`/procurement/orders/${o.id}/issue`, undefined, "Order issued. Record deliveries as they arrive.")}>
                Issue order
              </button>
            </div>
          )}
          {canBuy && (o.status === "draft" || o.status === "issued" || o.status === "partially_received") && (
            <div className="space-y-2 border-t border-slate-100 pt-4">
              {closing ? (
                <>
                  <label className="field-label">
                    Reason
                    <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} className="input" />
                  </label>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={busy || reason.trim().length < 3}
                      onClick={() => act(`/procurement/orders/${o.id}/${closing}`, { note: reason.trim() }, closing === "cancel" ? "Order cancelled." : "Order closed; the rest will not be delivered.")}
                    >
                      {closing === "cancel" ? "Cancel order" : "Close short"}
                    </button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setClosing(null)}>
                      Keep open
                    </button>
                  </div>
                </>
              ) : o.status === "partially_received" ? (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setClosing("close")}>
                  Close short…
                </button>
              ) : (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setClosing("cancel")}>
                  Cancel order…
                </button>
              )}
            </div>
          )}
        </aside>
      </div>

      {receiving && (
        <section className="card card-body">
          <ReceiveForm
            key={o.lines.map((l) => l.received_quantity).join("|")}
            order={o}
            warehouses={warehouses}
            onDone={(msg, err) => {
              setError(err);
              if (msg) {
                setNotice(msg);
                router.refresh();
              }
            }}
          />
        </section>
      )}

      <section className="card overflow-hidden" aria-labelledby="receipts">
        <h2 id="receipts" className="px-5 pt-5 text-base font-semibold text-slate-900 sm:px-6">
          Deliveries
        </h2>
        <p className="px-5 text-sm text-slate-500 sm:px-6">Each delivery is a receipt in the stock ledger. To undo one, reverse it on the item&apos;s inventory page; the order follows.</p>
        {o.receipts.length === 0 ? (
          <p className="px-5 pb-5 pt-3 text-sm text-slate-500 sm:px-6">Nothing received yet.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Entry</th>
                  <th>Item</th>
                  <th>Warehouse</th>
                  <th className="text-right">Quantity</th>
                  <th>Reference</th>
                </tr>
              </thead>
              <tbody>
                {o.receipts.map((m) => (
                  <tr key={m.movement_id}>
                    <td className="whitespace-nowrap text-slate-600">
                      {new Date(m.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
                      <span className="block text-xs text-slate-400">{m.created_by_name}</span>
                    </td>
                    <td>{KIND_LABEL[m.kind as Movement["kind"]] ?? m.kind}</td>
                    <td className="font-mono text-xs">{m.item_sku}</td>
                    <td className="font-mono text-xs">{m.warehouse_code}</td>
                    <td className={`text-right tabular-nums font-medium ${Number(m.quantity) > 0 ? "text-emerald-700" : "text-red-700"}`}>
                      {Number(m.quantity) > 0 ? "+" : ""}
                      {qty(m.quantity)}
                    </td>
                    <td className="text-slate-600">{m.reference}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

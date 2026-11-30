"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { OrderBadge, RequestBadge } from "@/components/procurement/StatusBadge";
import Icon from "@/components/ui/Icon";
import { apiPost, describeError } from "@/lib/client";
import { UNIT_LABEL, type Warehouse, newKey, qty } from "@/lib/inventory";
import { type PurchaseOrder, type PurchaseRequest, type Quote, day, money, unitPrice } from "@/lib/procurement";
import type { Supplier } from "@/lib/sourcing";

type Props = {
  request: PurchaseRequest;
  suppliers: Supplier[];
  warehouses: Warehouse[];
  isRequester: boolean;
  canApprove: boolean;
  canBuy: boolean;
};

function QuoteForm({ request, quote, onDone }: { request: PurchaseRequest; quote: Quote; onDone: (err: string | null) => void }) {
  const known = new Map(quote.lines.map((l) => [l.request_line_id, l]));
  const [prices, setPrices] = useState<Record<string, string>>(Object.fromEntries(request.lines.map((l) => [l.id, known.get(l.id)?.unit_price ? String(Number(known.get(l.id)?.unit_price)) : ""])));
  const [lead, setLead] = useState<Record<string, string>>(Object.fromEntries(request.lines.map((l) => [l.id, known.get(l.id)?.lead_time_days?.toString() ?? ""])));
  const [ref, setRef] = useState(quote.supplier_reference ?? "");
  const [validUntil, setValidUntil] = useState(quote.valid_until ?? "");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const lines = request.lines
      .filter((l) => prices[l.id]?.trim())
      .map((l) => ({ request_line_id: l.id, unit_price: prices[l.id].trim(), lead_time_days: lead[l.id]?.trim() ? Number(lead[l.id]) : null }));
    if (lines.length === 0) return onDone("Enter at least one price. Leave lines blank that the supplier did not quote.");
    setBusy(true);
    const res = await apiPost<PurchaseRequest>(`/procurement/quotes/${quote.id}/record`, {
      currency_code: "INR",
      supplier_reference: ref.trim() || null,
      valid_until: validUntil || null,
      lines,
    });
    setBusy(false);
    onDone(res.ok ? null : describeError(res.error));
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4" aria-label={`Prices from ${quote.supplier_name}`}>
      <p className="text-sm font-medium text-slate-900">Prices from {quote.supplier_name} (₹ per unit, before tax)</p>
      <fieldset disabled={busy} className="space-y-2">
        {request.lines.map((l) => (
          <div key={l.id} className="grid gap-2 sm:grid-cols-[1fr_9rem_8rem] sm:items-center">
            <span className="text-sm text-slate-700">
              {l.item_name} <span className="text-slate-500">· {qty(l.quantity)} {UNIT_LABEL[l.unit_code] ?? l.unit_code}</span>
            </span>
            <input value={prices[l.id]} onChange={(e) => setPrices({ ...prices, [l.id]: e.target.value })} inputMode="decimal" pattern="\d+(\.\d{1,6})?" placeholder="Not quoted" aria-label={`Unit price for ${l.item_name}`} className="input mt-0" />
            <input value={lead[l.id]} onChange={(e) => setLead({ ...lead, [l.id]: e.target.value })} inputMode="numeric" pattern="\d{1,3}" placeholder="Lead days" aria-label={`Lead time in days for ${l.item_name}`} className="input mt-0" />
          </div>
        ))}
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="field-label">
            Supplier&apos;s quote number <span className="font-normal text-slate-500">(optional)</span>
            <input value={ref} onChange={(e) => setRef(e.target.value)} maxLength={120} className="input" />
          </label>
          <label className="field-label">
            Valid until <span className="font-normal text-slate-500">(optional)</span>
            <input type="date" value={validUntil} onChange={(e) => setValidUntil(e.target.value)} className="input" />
          </label>
        </div>
      </fieldset>
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
          Save prices
        </button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => onDone(null)}>
          Close
        </button>
      </div>
    </form>
  );
}

export default function RequestView({ request: r, suppliers, warehouses, isRequester, canApprove, canBuy }: Props) {
  const router = useRouter();
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [supplier, setSupplier] = useState("");
  const [ordering, setOrdering] = useState<string | null>(null);
  const [warehouse, setWarehouse] = useState(warehouses[0]?.id ?? "");
  const [orderKey, setOrderKey] = useState(newKey);

  async function act(path: string, body: unknown, msg: string) {
    setBusy(true);
    const res = await apiPost<PurchaseRequest>(path, body);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setError(null);
    setNotice(msg);
    setNote("");
    router.refresh();
  }

  async function order(q: Quote) {
    setBusy(true);
    const res = await apiPost<PurchaseOrder>(`/procurement/quotes/${q.id}/order`, { warehouse_id: warehouse, idempotency_key: orderKey });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setOrderKey(newKey());
    router.push(`/app/purchasing/orders/${res.data.id}`);
  }

  const asked = new Set(r.quotes.map((q) => q.supplier_id));
  const free = suppliers.filter((s) => s.status === "active" && !asked.has(s.id));
  const received = r.quotes.filter((q) => q.status === "received");
  const quoting = ["submitted", "approved", "ordered"].includes(r.status);
  const canOrder = canBuy && ["approved", "ordered"].includes(r.status);
  const canCancel = (isRequester || canApprove) && ["draft", "submitted", "approved"].includes(r.status);

  return (
    <div className="space-y-6">
      {notice && <p role="status" className="alert-success">{notice}</p>}
      {error && <p role="alert" className="alert-error">{error}</p>}

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
        <section className="card overflow-hidden" aria-labelledby="lines">
          <div className="flex flex-wrap items-center justify-between gap-2 px-5 pt-5 sm:px-6">
            <h2 id="lines" className="text-base font-semibold text-slate-900">
              What is needed
            </h2>
            <RequestBadge status={r.status} />
          </div>
          <div className="mt-3 overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th className="text-right">Needed</th>
                  <th className="text-right">In stock</th>
                  <th className="text-right">On order</th>
                </tr>
              </thead>
              <tbody>
                {r.lines.map((l) => {
                  const unit = UNIT_LABEL[l.unit_code] ?? l.unit_code;
                  return (
                    <tr key={l.id}>
                      <td>
                        <Link href={`/app/inventory/${l.item_id}`} className="link font-medium">
                          {l.item_name}
                        </Link>
                        <span className="block text-xs text-slate-500">
                          {l.item_sku}
                          {l.note && ` · ${l.note}`}
                        </span>
                      </td>
                      <td className="text-right tabular-nums">
                        {qty(l.quantity)} {unit}
                      </td>
                      <td className="text-right tabular-nums text-slate-600">{qty(l.on_hand)}</td>
                      <td className="text-right tabular-nums text-slate-600">{Number(l.ordered) > 0 ? qty(l.ordered) : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {r.notes && <p className="border-t border-slate-100 px-5 py-3 text-sm text-slate-600 sm:px-6">{r.notes}</p>}
        </section>

        <aside className="card card-body space-y-4 text-sm" aria-label="Request details">
          <dl className="space-y-2">
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500">Raised by</dt>
              <dd className="text-right">{r.requested_by_name}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-slate-500">Needed by</dt>
              <dd>{day(r.needed_by)}</dd>
            </div>
            {r.decided_by_name && (
              <div className="flex justify-between gap-3">
                <dt className="text-slate-500">{r.status === "rejected" ? "Rejected by" : "Approved by"}</dt>
                <dd className="text-right">
                  {r.decided_by_name}
                  <span className="block text-xs text-slate-500">{day(r.decided_at)}</span>
                </dd>
              </div>
            )}
          </dl>
          {r.decision_note && <p className="rounded-lg bg-slate-50 px-3 py-2 text-slate-700">“{r.decision_note}”</p>}

          {r.status === "draft" && isRequester && (
            <button type="button" className="btn btn-primary w-full" disabled={busy} onClick={() => act(`/procurement/requests/${r.id}/submit`, undefined, "Sent for approval.")}>
              Submit for approval
            </button>
          )}
          {r.status === "submitted" && canApprove && (
            <div className="space-y-2 border-t border-slate-100 pt-4">
              <label className="field-label">
                Note <span className="font-normal text-slate-500">(needed to reject)</span>
                <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} className="input" />
              </label>
              <div className="flex gap-2">
                <button type="button" className="btn btn-primary flex-1" disabled={busy} onClick={() => act(`/procurement/requests/${r.id}/approve`, { note: note.trim() || null }, "Request approved. Buyers can now order.")}>
                  Approve
                </button>
                <button type="button" className="btn btn-danger flex-1" disabled={busy || note.trim().length < 3} onClick={() => act(`/procurement/requests/${r.id}/reject`, { note: note.trim() }, "Request rejected.")}>
                  Reject
                </button>
              </div>
            </div>
          )}
          {r.status === "submitted" && !canApprove && <p className="text-slate-500">Waiting for an owner or admin to approve.</p>}
          {canCancel && (
            <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => act(`/procurement/requests/${r.id}/cancel`, {}, "Request cancelled.")}>
              Cancel request
            </button>
          )}
        </aside>
      </div>

      {(quoting || r.quotes.length > 0) && (
        <section className="card overflow-hidden" aria-labelledby="quotes">
          <div className="px-5 pt-5 sm:px-6">
            <h2 id="quotes" className="text-base font-semibold text-slate-900">
              Supplier quotes
            </h2>
            <p className="text-sm text-slate-500">Ask suppliers, then enter the prices they send. The lowest price on each line is marked. Quotes are prices only, not stock.</p>
          </div>

          {r.quotes.length > 0 && (
            <div className="mt-3 overflow-x-auto">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Item</th>
                    {r.quotes.map((q) => (
                      <th key={q.id} className="text-right">
                        {q.supplier_name}
                        <span className="block text-xs font-normal normal-case text-slate-500">
                          {q.status === "requested" ? "Waiting for prices" : q.status === "declined" ? "Declined" : q.supplier_reference ? `Quote ${q.supplier_reference}` : `Received ${day(q.responded_at)}`}
                        </span>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {r.lines.map((l) => (
                    <tr key={l.id}>
                      <td>
                        {l.item_name}
                        <span className="block text-xs text-slate-500">
                          {qty(l.quantity)} {UNIT_LABEL[l.unit_code] ?? l.unit_code}
                        </span>
                      </td>
                      {r.quotes.map((q) => {
                        const ql = q.lines.find((x) => x.request_line_id === l.id);
                        const best = received.length > 1 && l.best_quote_id === q.id;
                        return (
                          <td key={q.id} className={`text-right tabular-nums ${best ? "bg-emerald-50" : ""}`}>
                            {ql ? (
                              <>
                                <span className={best ? "font-semibold text-emerald-800" : ""}>{unitPrice(ql.unit_price, q.currency_code ?? "INR")}</span>
                                {best && <span className="ml-1 text-xs text-emerald-700">lowest</span>}
                                <span className="block text-xs text-slate-500">
                                  {money(ql.line_total, q.currency_code ?? "INR")}
                                  {ql.lead_time_days !== null && ` · ${ql.lead_time_days} d`}
                                </span>
                              </>
                            ) : (
                              <span className="text-slate-400">{q.status === "received" ? "Not quoted" : "—"}</span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                  <tr className="bg-slate-50 font-medium">
                    <td>Total before tax</td>
                    {r.quotes.map((q) => (
                      <td key={q.id} className="text-right tabular-nums">
                        {q.total !== null ? money(q.total, q.currency_code ?? "INR") : "—"}
                        {q.status === "received" && q.quoted_lines < r.lines.length && <span className="block text-xs font-normal text-amber-700">{q.quoted_lines} of {r.lines.length} lines</span>}
                        {q.valid_until && <span className="block text-xs font-normal text-slate-500">valid to {day(q.valid_until)}</span>}
                      </td>
                    ))}
                  </tr>
                  {canBuy && (
                    <tr>
                      <td />
                      {r.quotes.map((q) => (
                        <td key={q.id} className="space-y-1 text-right">
                          {q.order_id ? (
                            <Link href={`/app/purchasing/orders/${q.order_id}`} className="link text-sm">
                              View order
                            </Link>
                          ) : (
                            quoting && (
                              <span className="flex flex-col items-end gap-1">
                                {canOrder && q.status === "received" && (
                                  <button type="button" className="btn btn-primary btn-sm" onClick={() => setOrdering(ordering === q.id ? null : q.id)}>
                                    Order from this quote
                                  </button>
                                )}
                                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(editing === q.id ? null : q.id)}>
                                  {q.status === "received" ? "Edit prices" : "Enter prices"}
                                </button>
                                {q.status === "requested" && (
                                  <button type="button" className="btn btn-ghost btn-sm text-slate-500" disabled={busy} onClick={() => act(`/procurement/quotes/${q.id}/decline`, {}, `${q.supplier_name} marked as declined.`)}>
                                    Supplier declined
                                  </button>
                                )}
                              </span>
                            )
                          )}
                        </td>
                      ))}
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}

          <div className="space-y-4 p-5 sm:px-6">
            {ordering &&
              (() => {
                const q = r.quotes.find((x) => x.id === ordering);
                if (!q) return null;
                return (
                  <div className="flex flex-wrap items-end gap-3 rounded-lg border border-brand/30 bg-brand-soft/40 p-4">
                    <p className="w-full text-sm text-slate-700">
                      Raise a draft purchase order to <span className="font-medium">{q.supplier_name}</span> for the {q.quoted_lines} quoted line{q.quoted_lines === 1 ? "" : "s"}, {money(q.total, q.currency_code ?? "INR")} before tax.
                    </p>
                    <label className="field-label">
                      Deliver to
                      <select value={warehouse} onChange={(e) => setWarehouse(e.target.value)} className="input">
                        {warehouses.map((w) => (
                          <option key={w.id} value={w.id}>
                            {w.code} · {w.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <button type="button" className="btn btn-primary" disabled={busy || !warehouse} onClick={() => order(q)}>
                      Create draft order
                    </button>
                    {warehouses.length === 0 && <p className="text-sm text-amber-700">Add a warehouse on the Inventory page first.</p>}
                  </div>
                );
              })()}
            {editing &&
              (() => {
                const q = r.quotes.find((x) => x.id === editing);
                return q ? (
                  <QuoteForm
                    request={r}
                    quote={q}
                    onDone={(err) => {
                      if (err) return setError(err);
                      setError(null);
                      setNotice(`Prices from ${q.supplier_name} saved.`);
                      setEditing(null);
                      router.refresh();
                    }}
                  />
                ) : null;
              })()}
            {canBuy && quoting && (
              <form
                className="flex flex-wrap items-end gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  act(`/procurement/requests/${r.id}/quotes`, { supplier_id: supplier }, "Supplier added. Enter their prices when they reply.").then(() => setSupplier(""));
                }}
              >
                <label className="field-label">
                  Ask another supplier
                  <select required value={supplier} onChange={(e) => setSupplier(e.target.value)} className="input">
                    <option value="">Choose…</option>
                    {free.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                </label>
                <button type="submit" className="btn btn-secondary" disabled={busy || !supplier}>
                  <Icon name="plus" className="h-4 w-4" />
                  Add to quotes
                </button>
                {free.length === 0 && <span className="text-sm text-slate-500">All your active suppliers are already on this request.</span>}
              </form>
            )}
            {received.length === 0 && r.quotes.length > 0 && <p className="text-sm text-slate-500">No prices entered yet.</p>}
          </div>
        </section>
      )}

      {r.orders.length > 0 && (
        <section className="card overflow-hidden" aria-labelledby="orders">
          <h2 id="orders" className="px-5 pt-5 text-base font-semibold text-slate-900 sm:px-6">
            Orders from this request
          </h2>
          <ul className="mt-3 divide-y divide-slate-100">
            {r.orders.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 sm:px-6">
                <span>
                  <Link href={`/app/purchasing/orders/${o.id}`} className="link font-medium">
                    {o.code}
                  </Link>{" "}
                  <span className="text-slate-600">· {o.supplier_name}</span>
                </span>
                <span className="flex items-center gap-3">
                  <span className="tabular-nums">{money(o.total, o.currency_code)}</span>
                  <OrderBadge status={o.status} />
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

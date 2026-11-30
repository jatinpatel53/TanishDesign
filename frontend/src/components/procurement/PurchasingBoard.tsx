"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { OrderBadge, RequestBadge } from "@/components/procurement/StatusBadge";
import EmptyState from "@/components/ui/EmptyState";
import Icon from "@/components/ui/Icon";
import { apiPost, describeError } from "@/lib/client";
import { type StockItem, UNIT_LABEL, type Warehouse, newKey } from "@/lib/inventory";
import { type OrderSummary, type PurchaseOrder, type PurchaseRequest, type RequestSummary, day, money } from "@/lib/procurement";
import type { Supplier } from "@/lib/sourcing";

type Props = {
  tab: "requests" | "orders";
  requests: RequestSummary[];
  orders: OrderSummary[];
  items: StockItem[];
  warehouses: Warehouse[];
  suppliers: Supplier[];
  canRequest: boolean;
  canBuy: boolean;
};

type Line = { key: string; item_id: string; quantity: string; unit_price: string };

function blankLine(): Line {
  return { key: crypto.randomUUID(), item_id: "", quantity: "", unit_price: "" };
}

function LinesEditor({ lines, setLines, items, priced }: { lines: Line[]; setLines: (l: Line[]) => void; items: StockItem[]; priced: boolean }) {
  const used = new Set(lines.map((l) => l.item_id));
  const update = (k: string, patch: Partial<Line>) => setLines(lines.map((l) => (l.key === k ? { ...l, ...patch } : l)));
  return (
    <div className="space-y-2">
      {lines.map((l, i) => {
        const it = items.find((x) => x.id === l.item_id);
        return (
          <div key={l.key} className={`grid gap-2 ${priced ? "sm:grid-cols-[1fr_8rem_9rem_auto]" : "sm:grid-cols-[1fr_8rem_auto]"} sm:items-end`}>
            <label className="field-label">
              {i === 0 ? "Stock item" : <span className="sr-only">Stock item</span>}
              <select required value={l.item_id} onChange={(e) => update(l.key, { item_id: e.target.value })} className="input">
                <option value="">Choose…</option>
                {items.map((x) => (
                  <option key={x.id} value={x.id} disabled={used.has(x.id) && x.id !== l.item_id}>
                    {x.sku} · {x.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field-label">
              {i === 0 ? `Quantity` : <span className="sr-only">Quantity</span>}
              <span className="mt-1 flex items-center gap-1">
                <input required value={l.quantity} onChange={(e) => update(l.key, { quantity: e.target.value })} inputMode="decimal" pattern="\d+(\.\d{1,3})?" className="input mt-0" />
                {it && <span className="text-xs text-slate-500">{UNIT_LABEL[it.unit_code] ?? it.unit_code}</span>}
              </span>
            </label>
            {priced && (
              <label className="field-label">
                {i === 0 ? "Unit price, ₹" : <span className="sr-only">Unit price</span>}
                <input required value={l.unit_price} onChange={(e) => update(l.key, { unit_price: e.target.value })} inputMode="decimal" pattern="\d+(\.\d{1,6})?" className="input" />
              </label>
            )}
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              aria-label="Remove line"
              disabled={lines.length === 1}
              onClick={() => setLines(lines.filter((x) => x.key !== l.key))}
            >
              <Icon name="trash" className="h-4 w-4" />
            </button>
          </div>
        );
      })}
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines([...lines, blankLine()])} disabled={lines.length >= items.length}>
        <Icon name="plus" className="h-4 w-4" />
        Add line
      </button>
    </div>
  );
}

function RequestForm({ items, onCancel }: { items: StockItem[]; onCancel: () => void }) {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [neededBy, setNeededBy] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<Line[]>([blankLine()]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(submit: boolean) {
    setBusy(true);
    setError(null);
    const res = await apiPost<PurchaseRequest>("/procurement/requests", {
      title: title.trim(),
      needed_by: neededBy || null,
      notes: notes.trim() || null,
      lines: lines.map((l) => ({ item_id: l.item_id, quantity: l.quantity.trim() })),
    });
    if (!res.ok) {
      setBusy(false);
      return setError(describeError(res.error));
    }
    if (submit) await apiPost(`/procurement/requests/${res.data.id}/submit`);
    router.push(`/app/purchasing/requests/${res.data.id}`);
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        save(true);
      }}
      className="card card-body space-y-4"
      aria-label="New purchase request"
    >
      <h2 className="text-base font-semibold text-slate-900">New purchase request</h2>
      <fieldset disabled={busy} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
          <label className="field-label">
            What is it for?
            <input required value={title} onChange={(e) => setTitle(e.target.value)} maxLength={160} placeholder="Cables for the Patel rooftop" className="input" />
          </label>
          <label className="field-label">
            Needed by <span className="font-normal text-slate-500">(optional)</span>
            <input type="date" value={neededBy} onChange={(e) => setNeededBy(e.target.value)} className="input" />
          </label>
        </div>
        <LinesEditor lines={lines} setLines={setLines} items={items} priced={false} />
        <label className="field-label">
          Notes <span className="font-normal text-slate-500">(optional)</span>
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={2000} rows={2} className="input" />
        </label>
      </fieldset>
      {error && <p role="alert" className="alert-error">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className="btn btn-primary" disabled={busy}>
          Submit for approval
        </button>
        <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => save(false)}>
          Save as draft
        </button>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function OrderForm({ items, warehouses, suppliers, onCancel }: { items: StockItem[]; warehouses: Warehouse[]; suppliers: Supplier[]; onCancel: () => void }) {
  const router = useRouter();
  const [supplier, setSupplier] = useState("");
  const [warehouse, setWarehouse] = useState(warehouses[0]?.id ?? "");
  const [expected, setExpected] = useState("");
  const [lines, setLines] = useState<Line[]>([blankLine()]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [key] = useState(newKey);
  const total = lines.reduce((s, l) => s + (Number(l.quantity) || 0) * (Number(l.unit_price) || 0), 0);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const res = await apiPost<PurchaseOrder>("/procurement/orders", {
      supplier_id: supplier,
      warehouse_id: warehouse,
      expected_date: expected || null,
      lines: lines.map((l) => ({ item_id: l.item_id, quantity: l.quantity.trim(), unit_price: l.unit_price.trim() })),
      idempotency_key: key,
    });
    if (!res.ok) {
      setBusy(false);
      return setError(describeError(res.error));
    }
    router.push(`/app/purchasing/orders/${res.data.id}`);
  }

  return (
    <form onSubmit={submit} className="card card-body space-y-4" aria-label="New purchase order">
      <div>
        <h2 className="text-base font-semibold text-slate-900">New purchase order</h2>
        <p className="text-sm text-slate-500">For a direct buy. To compare suppliers first, raise a purchase request and record their quotes.</p>
      </div>
      <fieldset disabled={busy} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="field-label">
            Supplier
            <select required value={supplier} onChange={(e) => setSupplier(e.target.value)} className="input">
              <option value="">Choose…</option>
              {suppliers.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field-label">
            Deliver to
            <select required value={warehouse} onChange={(e) => setWarehouse(e.target.value)} className="input">
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.code} · {w.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field-label">
            Expected <span className="font-normal text-slate-500">(optional)</span>
            <input type="date" value={expected} onChange={(e) => setExpected(e.target.value)} className="input" />
          </label>
        </div>
        <LinesEditor lines={lines} setLines={setLines} items={items} priced />
      </fieldset>
      <p className="text-sm text-slate-600">
        Order value <span className="font-semibold tabular-nums text-slate-900">{money(total.toFixed(2))}</span> <span className="text-slate-500">before tax</span>
      </p>
      {error && <p role="alert" className="alert-error">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary" disabled={busy}>
          Create draft order
        </button>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

export default function PurchasingBoard({ tab, requests, orders, items, warehouses, suppliers, canRequest, canBuy }: Props) {
  const [adding, setAdding] = useState<"request" | "order" | null>(null);
  const activeItems = items.filter((i) => i.is_active);
  const activeSuppliers = suppliers.filter((s) => s.status === "active");
  const activeWarehouses = warehouses.filter((w) => w.is_active);
  const tabs: ["requests" | "orders", string, number][] = [
    ["requests", "Purchase requests", requests.filter((r) => ["draft", "submitted", "approved"].includes(r.status)).length],
    ["orders", "Purchase orders", orders.filter((o) => ["draft", "issued", "partially_received"].includes(o.status)).length],
  ];
  const missing =
    activeItems.length === 0 ? "Add stock items on the Inventory page first." : tab === "orders" && (activeSuppliers.length === 0 || activeWarehouses.length === 0) ? "You need an active supplier and a warehouse to order." : null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav className="flex gap-1 rounded-lg bg-slate-100 p-1" aria-label="Purchasing">
          {tabs.map(([k, label, open]) => (
            <Link
              key={k}
              href={`/app/purchasing${k === "orders" ? "?tab=orders" : ""}`}
              aria-current={tab === k ? "page" : undefined}
              className={`rounded-md px-3 py-1.5 text-sm font-medium ${tab === k ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
            >
              {label}
              {open > 0 && <span className="ml-1.5 rounded-full bg-brand-soft px-1.5 text-xs text-brand-dark">{open}</span>}
            </Link>
          ))}
        </nav>
        {tab === "requests" && canRequest && !adding && (
          <button type="button" className="btn btn-primary" onClick={() => setAdding("request")} disabled={activeItems.length === 0}>
            <Icon name="plus" className="h-4 w-4" />
            New request
          </button>
        )}
        {tab === "orders" && canBuy && !adding && (
          <button type="button" className="btn btn-primary" onClick={() => setAdding("order")} disabled={missing !== null}>
            <Icon name="plus" className="h-4 w-4" />
            New order
          </button>
        )}
      </div>
      {missing && (canRequest || canBuy) && <p className="text-sm text-slate-500">{missing}</p>}

      {adding === "request" && tab === "requests" && <RequestForm items={activeItems} onCancel={() => setAdding(null)} />}
      {adding === "order" && tab === "orders" && <OrderForm items={activeItems} warehouses={activeWarehouses} suppliers={activeSuppliers} onCancel={() => setAdding(null)} />}

      {tab === "requests" &&
        (requests.length === 0 ? (
          <EmptyState icon="file" title="No purchase requests yet">
            Anyone on the team can ask for stock. An owner or admin approves it, then a buyer collects supplier quotes and places the order.
          </EmptyState>
        ) : (
          <div className="card overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Request</th>
                  <th>Status</th>
                  <th className="text-right">Lines</th>
                  <th className="text-right">Quotes</th>
                  <th>Needed by</th>
                  <th>Raised by</th>
                </tr>
              </thead>
              <tbody>
                {requests.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <Link href={`/app/purchasing/requests/${r.id}`} className="link font-medium">
                        {r.code}
                      </Link>
                      <span className="block text-sm text-slate-600">{r.title}</span>
                    </td>
                    <td>
                      <RequestBadge status={r.status} />
                    </td>
                    <td className="text-right tabular-nums">{r.line_count}</td>
                    <td className="text-right tabular-nums">{r.quote_count}</td>
                    <td className="whitespace-nowrap">{day(r.needed_by)}</td>
                    <td className="text-slate-600">{r.requested_by_name}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}

      {tab === "orders" &&
        (orders.length === 0 ? (
          <EmptyState icon="truck" title="No purchase orders yet">
            Orders come from an approved request&apos;s best quote, or straight from here for a direct buy. Receiving an order adds the stock to your warehouse.
          </EmptyState>
        ) : (
          <div className="card overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Order</th>
                  <th>Status</th>
                  <th>Supplier</th>
                  <th className="text-right">Value</th>
                  <th>Received</th>
                  <th>Expected</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <tr key={o.id}>
                    <td>
                      <Link href={`/app/purchasing/orders/${o.id}`} className="link font-medium">
                        {o.code}
                      </Link>
                      <span className="block text-xs text-slate-500">
                        to {o.warehouse_code}
                        {o.request_code && ` · from ${o.request_code}`}
                      </span>
                    </td>
                    <td>
                      <OrderBadge status={o.status} />
                    </td>
                    <td>{o.supplier_name}</td>
                    <td className="text-right tabular-nums">{money(o.total, o.currency_code)}</td>
                    <td className="min-w-28">
                      <span className="flex items-center gap-2">
                        <span className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-200" aria-hidden>
                          <span className="block h-full bg-brand" style={{ width: `${o.received_percent}%` }} />
                        </span>
                        <span className="text-xs tabular-nums text-slate-600">{o.received_percent}%</span>
                      </span>
                    </td>
                    <td className="whitespace-nowrap">{day(o.expected_date)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
    </div>
  );
}

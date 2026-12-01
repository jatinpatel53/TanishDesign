"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiGet, apiPatch, apiPost, describeError } from "@/lib/client";
import {
  KIND_LABEL,
  type Movement,
  type MovementPage,
  type Posted,
  type StockItem,
  UNIT_LABEL,
  type Warehouse,
  newKey,
  qty,
} from "@/lib/inventory";

type Props = { item: StockItem; warehouses: Warehouse[]; ledger: MovementPage; canEdit: boolean; canShare?: boolean };
type Action = "receipt" | "issue" | "transfer" | "adjustment";

const ACTIONS: [Action, string, string][] = [
  ["receipt", "Receive", "Stock arriving from a supplier or a site return."],
  ["issue", "Issue", "Stock leaving for a project or a sale."],
  ["transfer", "Transfer", "Move stock between your warehouses."],
  ["adjustment", "Adjust", "Correct the count after a stock check, with a reason."],
];

function MovementForm({ item, warehouses, onPosted }: { item: StockItem; warehouses: Warehouse[]; onPosted: (msg: string) => void }) {
  const [action, setAction] = useState<Action>("receipt");
  const [wh, setWh] = useState(warehouses[0]?.id ?? "");
  const [to, setTo] = useState(warehouses[1]?.id ?? "");
  const [amount, setAmount] = useState("");
  const [direction, setDirection] = useState<"+" | "-">("-");
  const [cost, setCost] = useState("");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // One key per form fill: a double click or a retry after a network error posts once.
  const [key, setKey] = useState(newKey);
  const unit = UNIT_LABEL[item.unit_code] ?? item.unit_code;
  const available = item.balances.find((b) => b.warehouse_id === wh)?.on_hand ?? "0";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const common = { reference: reference.trim() || null, note: note.trim() || null, idempotency_key: key };
    const res =
      action === "transfer"
        ? await apiPost<Posted>("/inventory/transfers", { item_id: item.id, from_warehouse_id: wh, to_warehouse_id: to, quantity: amount.trim(), ...common })
        : await apiPost<Posted>("/inventory/movements", {
            warehouse_id: wh,
            item_id: item.id,
            kind: action,
            quantity: action === "adjustment" ? `${direction === "-" ? "-" : ""}${amount.trim()}` : amount.trim(),
            unit_cost: action === "receipt" && cost.trim() ? cost.trim() : null,
            currency_code: action === "receipt" && cost.trim() ? "INR" : null,
            ...common,
          });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setAmount("");
    setCost("");
    setReference("");
    setNote("");
    setKey(newKey());
    const label = ACTIONS.find((a) => a[0] === action)?.[1] ?? "Posted";
    onPosted(`${label}: ${qty(amount)} ${unit}. Stock updated.`);
  }

  if (warehouses.length === 0) return <p className="text-sm text-slate-600">Add a warehouse on the Inventory page first.</p>;

  return (
    <form onSubmit={submit} className="space-y-4">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" role="radiogroup" aria-label="Movement">
        {ACTIONS.map(([k, label, hint]) => (
          <button
            key={k}
            type="button"
            role="radio"
            aria-checked={action === k}
            disabled={k === "transfer" && warehouses.length < 2}
            onClick={() => setAction(k)}
            title={hint}
            className={`rounded-lg border px-3 py-2 text-sm font-medium disabled:opacity-40 ${
              action === k ? "border-brand bg-brand-soft text-brand-dark" : "border-slate-300 text-slate-600 hover:bg-slate-50"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      <p className="text-sm text-slate-500">{ACTIONS.find((a) => a[0] === action)?.[2]}</p>
      <fieldset disabled={busy} className="grid gap-3 sm:grid-cols-2">
        <label className="field-label">
          {action === "transfer" ? "From" : "Warehouse"}
          <select value={wh} onChange={(e) => setWh(e.target.value)} className="input">
            {warehouses.map((w) => (
              <option key={w.id} value={w.id}>
                {w.code} · {w.name}
              </option>
            ))}
          </select>
          <span className="hint block">On hand here: {qty(available)} {unit}</span>
        </label>
        {action === "transfer" ? (
          <label className="field-label">
            To
            <select value={to} onChange={(e) => setTo(e.target.value)} className="input">
              {warehouses
                .filter((w) => w.id !== wh)
                .map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.code} · {w.name}
                  </option>
                ))}
            </select>
          </label>
        ) : (
          <div />
        )}
        <label className="field-label">
          Quantity ({unit})
          <span className="mt-1 flex gap-2">
            {action === "adjustment" && (
              <select value={direction} onChange={(e) => setDirection(e.target.value as "+" | "-")} aria-label="Direction" className="input mt-0 w-28">
                <option value="-">Less</option>
                <option value="+">More</option>
              </select>
            )}
            <input required value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" pattern="\d+(\.\d{1,3})?" className="input mt-0" />
          </span>
        </label>
        {action === "receipt" && (
          <label className="field-label">
            Unit cost, ₹ <span className="font-normal text-slate-500">(optional)</span>
            <input value={cost} onChange={(e) => setCost(e.target.value)} inputMode="decimal" className="input" />
          </label>
        )}
        <label className="field-label">
          Reference <span className="font-normal text-slate-500">(GRN, challan, project)</span>
          <input value={reference} onChange={(e) => setReference(e.target.value)} maxLength={120} className="input" />
        </label>
        <label className="field-label">
          {action === "adjustment" ? "Reason" : "Note"} {action !== "adjustment" && <span className="font-normal text-slate-500">(optional)</span>}
          <input required={action === "adjustment"} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} className="input" />
        </label>
      </fieldset>
      {error && <p role="alert" className="alert-error">{error}</p>}
      <button type="submit" className="btn btn-primary" disabled={busy}>
        {busy ? "Posting…" : "Post to stock ledger"}
      </button>
    </form>
  );
}

function signed(v: string): string {
  const n = Number(v);
  return `${n > 0 ? "+" : ""}${qty(v)}`;
}

export default function StockItemView({ item, warehouses, ledger, canEdit, canShare = false }: Props) {
  const router = useRouter();
  const [rows, setRows] = useState<Movement[]>(ledger.items);
  const [cursor, setCursor] = useState(ledger.next_cursor);
  const [seen, setSeen] = useState(ledger);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reversing, setReversing] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [reorder, setReorder] = useState(item.reorder_level === null ? "" : String(Number(item.reorder_level)));
  const [shared, setShared] = useState(item.shared);
  const [price, setPrice] = useState(item.partner_price === null ? "" : String(Number(item.partner_price)));
  const unit = UNIT_LABEL[item.unit_code] ?? item.unit_code;

  // A refresh brings a new first page: start the list again from it.
  if (seen !== ledger) {
    setSeen(ledger);
    setRows(ledger.items);
    setCursor(ledger.next_cursor);
  }

  async function more() {
    if (!cursor) return;
    const res = await apiGet<MovementPage>(`/inventory/movements?item_id=${item.id}&limit=50&cursor=${encodeURIComponent(cursor)}`);
    if (!res.ok) return setError(describeError(res.error));
    setRows((r) => [...r, ...res.data.items]);
    setCursor(res.data.next_cursor);
  }

  async function reverse(m: Movement) {
    const res = await apiPost<Posted>(`/inventory/movements/${m.id}/reverse`, { note: reason.trim() });
    if (!res.ok) return setError(describeError(res.error));
    setError(null);
    setReversing(null);
    setReason("");
    setNotice(m.transfer_id ? "Transfer reversed in both warehouses." : "Movement reversed.");
    router.refresh();
  }

  async function saveItem(body: Record<string, unknown>, msg: string): Promise<boolean> {
    const res = await apiPatch<StockItem>(`/inventory/items/${item.id}`, body);
    if (!res.ok) {
      setError(describeError(res.error));
      return false;
    }
    setError(null);
    setNotice(msg);
    router.refresh();
    return true;
  }

  return (
    <div className="space-y-6">
      {notice && <p role="status" className="alert-success">{notice}</p>}
      {error && <p role="alert" className="alert-error">{error}</p>}

      <div className="grid items-start gap-6 lg:grid-cols-[20rem_1fr]">
        <section className="card card-body space-y-4" aria-labelledby="on-hand">
          <div>
            <p id="on-hand" className="text-sm text-slate-500">
              On hand
            </p>
            <p className="text-3xl font-semibold tabular-nums text-slate-900">
              {qty(item.on_hand)} <span className="text-base font-normal text-slate-500">{unit}</span>
            </p>
            {item.below_reorder && <p className="mt-1 text-sm font-medium text-amber-700">Below the reorder level of {qty(item.reorder_level ?? "0")}.</p>}
            {!item.is_active && <p className="mt-1 text-sm text-slate-500">This item is archived.</p>}
          </div>
          <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 text-sm">
            {item.balances.length === 0 && <li className="px-3 py-2 text-slate-500">No stock recorded yet.</li>}
            {item.balances.map((b) => (
              <li key={b.warehouse_id} className="flex justify-between gap-3 px-3 py-2">
                <span>
                  <span className="font-mono font-semibold">{b.warehouse_code}</span> <span className="text-slate-500">{b.warehouse_name}</span>
                </span>
                <span className="tabular-nums">{qty(b.on_hand)}</span>
              </li>
            ))}
          </ul>
          {canEdit && (
            <div className="space-y-2 border-t border-slate-100 pt-4">
              <label className="field-label">
                Reorder level ({unit})
                <span className="mt-1 flex gap-2">
                  <input value={reorder} onChange={(e) => setReorder(e.target.value)} inputMode="decimal" placeholder="None" className="input mt-0" />
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => saveItem({ reorder_level: reorder.trim() || null }, "Reorder level saved.")}>
                    Save
                  </button>
                </span>
              </label>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => saveItem({ is_active: !item.is_active }, item.is_active ? "Item archived." : "Item restored.")}>
                {item.is_active ? "Archive item" : "Restore item"}
              </button>
            </div>
          )}
          {canShare && (
            <div className="space-y-2 border-t border-slate-100 pt-4" aria-label="JNM stock sharing">
              <p className="text-sm font-semibold text-slate-900">JNM stock for partners</p>
              {item.product_id === null ? (
                <p className="text-sm text-slate-500">Only items linked to a catalogue product can be shared, so partners&apos; bills of materials can match them.</p>
              ) : (
                <>
                  <label className="flex items-center gap-2 text-sm text-slate-700">
                    <input
                      type="checkbox"
                      checked={shared}
                      onChange={async (e) => {
                        const on = e.target.checked;
                        setShared(on);
                        if (!(await saveItem({ shared: on }, on ? "Shared: allowed companies now see this item." : "No longer shared with other companies."))) setShared(!on);
                      }}
                    />
                    Show to companies allowed JNM stock
                  </label>
                  <label className="field-label">
                    Partner price (INR per {unit}, before tax)
                    <span className="mt-1 flex gap-2">
                      <input value={price} onChange={(e) => setPrice(e.target.value)} inputMode="decimal" placeholder="Not set" className="input mt-0" />
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => saveItem({ partner_price: price.trim() || null }, "Partner price saved.")}>
                        Save
                      </button>
                    </span>
                  </label>
                  <p className="text-xs text-slate-500">
                    {shared
                      ? item.partner_price === null
                        ? "Shown as stock only. Set a price so partners can price bills of materials from it."
                        : "Partners see the quantity on hand and this price."
                      : "Not shown to anyone outside your company."}
                  </p>
                </>
              )}
            </div>
          )}
        </section>

        {canEdit && item.is_active && (
          <section className="card card-body" aria-label="Record a stock movement">
            <MovementForm
              item={item}
              warehouses={warehouses}
              onPosted={(msg) => {
                setNotice(msg);
                setError(null);
                router.refresh();
              }}
            />
          </section>
        )}
      </div>

      <section className="card overflow-hidden" aria-labelledby="ledger">
        <h2 id="ledger" className="px-5 pt-5 text-base font-semibold text-slate-900 sm:px-6">
          Stock ledger
        </h2>
        <p className="px-5 text-sm text-slate-500 sm:px-6">Entries are never edited or deleted. A reversal adds a new entry that undoes an earlier one.</p>
        {rows.length === 0 ? (
          <p className="px-5 pb-5 pt-3 text-sm text-slate-500 sm:px-6">Nothing posted yet.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Entry</th>
                  <th>Warehouse</th>
                  <th className="text-right">Change</th>
                  <th className="text-right">Balance</th>
                  <th>Reference / note</th>
                  {canEdit && <th />}
                </tr>
              </thead>
              <tbody>
                {rows.map((m) => (
                  <tr key={m.id}>
                    <td className="whitespace-nowrap text-slate-600">
                      {new Date(m.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
                      <span className="block text-xs text-slate-400">{m.created_by_name}</span>
                    </td>
                    <td>
                      {KIND_LABEL[m.kind]}
                      {m.reversed_by_id && <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600">reversed</span>}
                    </td>
                    <td className="font-mono text-xs">{m.warehouse_code}</td>
                    <td className={`text-right tabular-nums font-medium ${Number(m.quantity) > 0 ? "text-emerald-700" : "text-red-700"}`}>{signed(m.quantity)}</td>
                    <td className="text-right tabular-nums">{qty(m.balance_after)}</td>
                    <td className="max-w-xs text-sm text-slate-600">
                      {m.reference && <span className="block font-medium text-slate-700">{m.reference}</span>}
                      {m.note}
                      {m.unit_cost && (
                        <span className="block text-xs text-slate-500">
                          {m.currency_code} {Number(m.unit_cost).toLocaleString("en-IN")} / {unit}
                        </span>
                      )}
                    </td>
                    {canEdit && (
                      <td className="text-right">
                        {m.kind !== "reversal" && !m.reversed_by_id && (m.kind !== "transfer_in" || !m.transfer_id) &&
                          (reversing === m.id ? (
                            <span className="flex items-center justify-end gap-2">
                              <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why?" aria-label="Reason for reversal" className="input mt-0 w-40" />
                              <button type="button" className="btn btn-danger btn-sm" disabled={reason.trim().length < 3} onClick={() => reverse(m)}>
                                Reverse
                              </button>
                              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setReversing(null)}>
                                Keep
                              </button>
                            </span>
                          ) : (
                            <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setReversing(m.id); setReason(""); }}>
                              Reverse…
                            </button>
                          ))}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {cursor && (
          <div className="border-t border-slate-100 p-3 text-center">
            <button type="button" className="btn btn-ghost btn-sm" onClick={more}>
              Show older entries
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

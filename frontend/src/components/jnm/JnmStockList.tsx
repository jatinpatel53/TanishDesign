"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { type JnmItem, inr, qty } from "@/lib/jnm";

export default function JnmStockList({ items, isSource }: { items: JnmItem[]; isSource: boolean }) {
  const [q, setQ] = useState("");
  const [inStock, setInStock] = useState(false);
  const shown = useMemo(() => {
    const n = q.trim().toLowerCase();
    return items.filter(
      (i) =>
        (!inStock || Number(i.on_hand) > 0) &&
        (!n || [i.sku, i.name, i.manufacturer, i.model].some((x) => x?.toLowerCase().includes(n))),
    );
  }, [items, q, inStock]);

  return (
    <div className="space-y-4">
      {isSource && (
        <p className="rounded-lg bg-brand-soft p-3 text-sm text-brand-dark">
          This is what allowed companies see. Choose what is shared and its price on each item in{" "}
          <Link href="/app/inventory" className="font-semibold underline">
            Inventory
          </Link>
          .
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search SKU, maker or model" aria-label="Search JNM stock" className="input mt-0 w-full sm:w-72" />
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={inStock} onChange={(e) => setInStock(e.target.checked)} />
          In stock only
        </label>
        <span className="text-sm text-slate-500">
          {shown.length} of {items.length} items
        </span>
      </div>
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Item</th>
              <th>SKU</th>
              <th className="text-right">On hand</th>
              <th className="text-right">Partner price</th>
            </tr>
          </thead>
          <tbody>
            {shown.length === 0 && (
              <tr>
                <td colSpan={4} className="text-slate-500">
                  {items.length === 0 ? "JNM has not shared any items yet." : "No items match."}
                </td>
              </tr>
            )}
            {shown.map((i) => (
              <tr key={i.id}>
                <td>
                  <span className="font-medium text-slate-900">{[i.manufacturer, i.model].filter(Boolean).join(" ") || i.name}</span>
                  {i.name && (i.manufacturer || i.model) && <span className="block text-xs text-slate-500">{i.name}</span>}
                </td>
                <td className="font-mono text-xs text-slate-600">{i.sku}</td>
                <td className={`text-right tabular-nums ${Number(i.on_hand) > 0 ? "text-slate-900" : "text-slate-400"}`}>
                  {qty(i.on_hand)} {i.unit_code}
                </td>
                <td className="text-right tabular-nums">
                  {i.unit_price !== null ? (
                    <>
                      {inr(i.unit_price)}
                      <span className="block text-xs text-slate-500">per {i.unit_code}, before tax</span>
                    </>
                  ) : (
                    <span className="text-slate-400">Ask JNM</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

"use client";

import Link from "next/link";
import { useState } from "react";

import StatusBadge from "@/components/catalogue/StatusBadge";
import type { ProductPage } from "@/lib/catalogue";
import { apiGet, describeError } from "@/lib/client";

type Props = { initial: ProductPage; query: string; filtered: boolean; canEdit: boolean };

export default function ProductList({ initial, query, filtered, canEdit }: Props) {
  const [items, setItems] = useState(initial.items);
  const [cursor, setCursor] = useState(initial.next_cursor);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function more() {
    if (!cursor) return;
    setBusy(true);
    setError(null);
    const params = new URLSearchParams(query);
    params.set("cursor", cursor);
    const res = await apiGet<ProductPage>(`/catalogue/products?${params}`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setItems((prev) => [...prev, ...res.data.items]);
    setCursor(res.data.next_cursor);
  }

  if (items.length === 0) {
    return (
      <p className="mt-6 text-slate-600">
        {filtered ? "No products match these filters." : canEdit ? "No products yet. Add your first one." : "No products yet."}
      </p>
    );
  }

  return (
    <div className="mt-6">
      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-slate-600">
            <tr>
              <th scope="col" className="px-4 py-2 font-medium">Product</th>
              <th scope="col" className="px-4 py-2 font-medium">Category</th>
              <th scope="col" className="px-4 py-2 font-medium">Part number</th>
              <th scope="col" className="px-4 py-2 font-medium">Specification</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {items.map((p) => (
              <tr key={p.id}>
                <td className="px-4 py-2">
                  <Link href={`/app/catalogue/${p.id}`} className="font-medium text-brand hover:underline">
                    {p.model}
                  </Link>
                  <p className="text-slate-500">
                    {p.manufacturer?.name ?? "No manufacturer"}
                    {p.scope === "global" && <span className="ml-2 rounded bg-sky-100 px-1.5 py-0.5 text-xs text-sky-800">Global</span>}
                  </p>
                </td>
                <td className="px-4 py-2">{p.category_name}</td>
                <td className="px-4 py-2 font-mono text-xs">{p.mpn ?? p.sku ?? "—"}</td>
                <td className="space-x-1 px-4 py-2">
                  {p.current_version && <StatusBadge status="approved" prefix={`v${p.current_version.version_number}`} />}
                  {p.open_version && <StatusBadge status={p.open_version.status} prefix={`v${p.open_version.version_number}`} />}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      {cursor && (
        <button
          type="button"
          onClick={more}
          disabled={busy}
          className="mt-4 rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"
        >
          {busy ? "Loading…" : "Show more"}
        </button>
      )}
    </div>
  );
}

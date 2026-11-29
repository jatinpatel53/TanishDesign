"use client";

import Link from "next/link";
import { useState } from "react";

import StatusBadge from "@/components/catalogue/StatusBadge";
import EmptyState from "@/components/ui/EmptyState";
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
      <div className="mt-6">
        <EmptyState icon="box" title={filtered ? "No matching products" : "No products yet"}>
          {filtered ? "Try a different search, category or source." : canEdit ? "Add your first product, or import a spreadsheet of your existing ones." : "Products appear here once your team adds them."}
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="mt-6">
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">Product</th>
              <th scope="col">Category</th>
              <th scope="col">Part number</th>
              <th scope="col">Specification</th>
            </tr>
          </thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.id}>
                <td>
                  <Link href={`/app/catalogue/${p.id}`} className="link">
                    {p.model}
                  </Link>
                  <p className="text-slate-500">
                    {p.manufacturer?.name ?? "No manufacturer"}
                    {p.scope === "global" && <span className="ml-2 rounded bg-sky-100 px-1.5 py-0.5 text-xs text-sky-800">Global</span>}
                  </p>
                </td>
                <td>{p.category_name}</td>
                <td className="font-mono text-xs">{p.mpn ?? p.sku ?? "—"}</td>
                <td className="space-x-1">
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
          className="mt-4 btn btn-secondary"
        >
          {busy ? "Loading…" : "Show more"}
        </button>
      )}
    </div>
  );
}

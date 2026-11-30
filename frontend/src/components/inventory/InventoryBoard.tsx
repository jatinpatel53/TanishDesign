"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import EmptyState from "@/components/ui/EmptyState";
import Icon from "@/components/ui/Icon";
import type { Product, ProductPage } from "@/lib/catalogue";
import { apiGet, apiPatch, apiPost, describeError } from "@/lib/client";
import { type StockItem, type Warehouse, UNIT_LABEL, qty } from "@/lib/inventory";

type Props = { items: StockItem[]; warehouses: Warehouse[]; canEdit: boolean };

function WarehouseForm({ onDone }: { onDone: (err: string | null) => void }) {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [city, setCity] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const res = await apiPost<Warehouse>("/inventory/warehouses", { code: code.trim().toUpperCase(), name: name.trim(), city: city.trim() || null });
    setBusy(false);
    if (res.ok) {
      setCode("");
      setName("");
      setCity("");
    }
    onDone(res.ok ? null : describeError(res.error));
  }
  return (
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-[8rem_1fr_1fr_auto] sm:items-end">
      <label className="field-label">
        Code
        <input required value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} pattern="[A-Z0-9][A-Z0-9\-]{0,19}" placeholder="PUNE" className="input font-mono" />
      </label>
      <label className="field-label">
        Name
        <input required value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="Pune store" className="input" />
      </label>
      <label className="field-label">
        City
        <input value={city} onChange={(e) => setCity(e.target.value)} maxLength={80} className="input" />
      </label>
      <button type="submit" className="btn btn-secondary" disabled={busy}>
        <Icon name="plus" className="h-4 w-4" />
        Add warehouse
      </button>
    </form>
  );
}

function ItemForm({ onDone }: { onDone: (err: string | null, id?: string) => void }) {
  const [linked, setLinked] = useState(true);
  const [q, setQ] = useState("");
  const [results, setResults] = useState<Product[]>([]);
  const [product, setProduct] = useState<Product | null>(null);
  const [sku, setSku] = useState("");
  const [name, setName] = useState("");
  const [unit, setUnit] = useState("nos");
  const [reorder, setReorder] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!linked || product) return;
    let live = true;
    const t = setTimeout(async () => {
      const params = new URLSearchParams({ limit: "8" });
      if (q.trim()) params.set("q", q.trim());
      const res = await apiGet<ProductPage>(`/catalogue/products?${params}`);
      if (live && res.ok) setResults(res.data.items);
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [q, linked, product]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const res = await apiPost<StockItem>("/inventory/items", {
      product_id: linked ? product?.id ?? null : null,
      sku: sku.trim(),
      name: name.trim() || null,
      unit_code: unit,
      reorder_level: reorder.trim() || null,
    });
    setBusy(false);
    onDone(res.ok ? null : describeError(res.error), res.ok ? res.data.id : undefined);
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <div className="flex gap-2 text-sm" role="radiogroup" aria-label="Item type">
        {([
          [true, "Catalogue product"],
          [false, "Other item (cable, sundries)"],
        ] as const).map(([v, label]) => (
          <button
            key={label}
            type="button"
            role="radio"
            aria-checked={linked === v}
            onClick={() => setLinked(v)}
            className={`rounded-lg border px-3 py-1.5 ${linked === v ? "border-brand bg-brand-soft text-brand-dark" : "border-slate-300 text-slate-600"}`}
          >
            {label}
          </button>
        ))}
      </div>
      {linked &&
        (product ? (
          <div className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm">
            <span>
              <span className="font-medium text-slate-900">
                {product.manufacturer?.name} {product.model}
              </span>{" "}
              <span className="text-slate-500">· {product.category_name}</span>
            </span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setProduct(null)}>
              Change
            </button>
          </div>
        ) : (
          <div>
            <label className="field-label">
              Find the product
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Model, maker or part number" className="input" />
            </label>
            <ul className="mt-2 max-h-56 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200">
              {results.length === 0 && <li className="px-3 py-2 text-sm text-slate-500">No products found.</li>}
              {results.map((p) => (
                <li key={p.id}>
                  <button
                    type="button"
                    className="w-full px-3 py-2 text-left text-sm hover:bg-slate-50"
                    onClick={() => {
                      setProduct(p);
                      if (!sku) setSku(p.sku ?? p.mpn ?? p.model.toUpperCase().replace(/\s+/g, "-").slice(0, 60));
                    }}
                  >
                    <span className="font-medium text-slate-900">
                      {p.manufacturer?.name} {p.model}
                    </span>{" "}
                    <span className="text-slate-500">· {p.category_name}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      <div className="grid gap-3 sm:grid-cols-4">
        <label className="field-label">
          SKU
          <input required value={sku} onChange={(e) => setSku(e.target.value)} maxLength={60} className="input font-mono" />
        </label>
        <label className="field-label sm:col-span-2">
          Name {linked && <span className="font-normal text-slate-500">(optional)</span>}
          <input required={!linked} value={name} onChange={(e) => setName(e.target.value)} maxLength={200} placeholder={linked ? "Maker and model" : "DC cable 4 sq mm"} className="input" />
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="field-label">
            Unit
            <select value={unit} onChange={(e) => setUnit(e.target.value)} className="input">
              {Object.entries(UNIT_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label className="field-label">
            Reorder at
            <input value={reorder} onChange={(e) => setReorder(e.target.value)} inputMode="decimal" placeholder="—" className="input" />
          </label>
        </div>
      </div>
      <button type="submit" className="btn btn-primary" disabled={busy || (linked && !product)}>
        <Icon name="plus" className="h-4 w-4" />
        Add stock item
      </button>
    </form>
  );
}

export default function InventoryBoard({ items, warehouses, canEdit }: Props) {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const [adding, setAdding] = useState<"item" | "warehouse" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const active = warehouses.filter((w) => w.is_active);
  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return items.filter((i) => (showInactive || i.is_active) && (!t || i.sku.toLowerCase().includes(t) || i.name.toLowerCase().includes(t)));
  }, [items, q, showInactive]);
  const low = items.filter((i) => i.is_active && i.below_reorder).length;

  async function toggleWarehouse(w: Warehouse) {
    const res = await apiPatch(`/inventory/warehouses/${w.id}`, { is_active: !w.is_active });
    if (!res.ok) return setError(describeError(res.error));
    setError(null);
    router.refresh();
  }

  return (
    <div className="space-y-6">
      {error && <p role="alert" className="alert-error">{error}</p>}

      <div className="grid gap-4 sm:grid-cols-3">
        <div className="card card-body">
          <p className="text-sm text-slate-500">Stock items</p>
          <p className="mt-0.5 text-2xl font-semibold tabular-nums text-slate-900">{items.filter((i) => i.is_active).length}</p>
        </div>
        <div className="card card-body">
          <p className="text-sm text-slate-500">Warehouses</p>
          <p className="mt-0.5 text-2xl font-semibold tabular-nums text-slate-900">{active.length}</p>
        </div>
        <div className="card card-body">
          <p className="text-sm text-slate-500">Below reorder level</p>
          <p className={`mt-0.5 text-2xl font-semibold tabular-nums ${low ? "text-amber-700" : "text-slate-900"}`}>{low}</p>
        </div>
      </div>

      {warehouses.length === 0 ? (
        <EmptyState icon="building" title="No warehouses yet">
          Stock is always held in a warehouse, store or yard.{" "}
          {canEdit ? "Add one below to start recording stock." : "An owner, admin or warehouse user can add one."}
        </EmptyState>
      ) : null}

      {canEdit && (
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-primary" onClick={() => setAdding(adding === "item" ? null : "item")} disabled={warehouses.length === 0}>
            <Icon name="plus" className="h-4 w-4" />
            Add stock item
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => setAdding(adding === "warehouse" ? null : "warehouse")}>
            <Icon name="building" className="h-4 w-4" />
            Warehouses
          </button>
        </div>
      )}

      {adding === "item" && (
        <div className="card card-body">
          <ItemForm
            onDone={(err, id) => {
              setError(err);
              if (!err && id) router.push(`/app/inventory/${id}`);
            }}
          />
        </div>
      )}

      {(adding === "warehouse" || (canEdit && warehouses.length === 0)) && (
        <div className="card card-body space-y-4">
          <h2 className="text-base font-semibold text-slate-900">Warehouses</h2>
          {warehouses.length > 0 && (
            <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
              {warehouses.map((w) => (
                <li key={w.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                  <span className={w.is_active ? "" : "text-slate-400"}>
                    <span className="font-mono font-semibold">{w.code}</span> · {w.name}
                    {w.city && <span className="text-slate-500"> · {w.city}</span>}
                    {!w.is_active && " (closed)"}
                  </span>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => toggleWarehouse(w)}>
                    {w.is_active ? "Close" : "Reopen"}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <WarehouseForm
            onDone={(err) => {
              setError(err);
              if (!err) {
                setAdding("warehouse");
                router.refresh();
              }
            }}
          />
        </div>
      )}

      {items.length > 0 && (
        <section className="card overflow-hidden">
          <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 px-4 py-3">
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search SKU or name" aria-label="Search stock" className="input mt-0 max-w-xs" />
            <label className="flex items-center gap-2 text-sm text-slate-600">
              <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
              Show archived items
            </label>
          </div>
          <div className="overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Item</th>
                  {active.map((w) => (
                    <th key={w.id} className="text-right">
                      {w.code}
                    </th>
                  ))}
                  <th className="text-right">Total</th>
                  <th>Unit</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((i) => (
                  <tr key={i.id} className={i.is_active ? "" : "opacity-60"}>
                    <td>
                      <Link href={`/app/inventory/${i.id}`} className="link">
                        {i.name}
                      </Link>
                      <span className="block font-mono text-xs text-slate-500">{i.sku}</span>
                    </td>
                    {active.map((w) => {
                      const b = i.balances.find((x) => x.warehouse_id === w.id);
                      return (
                        <td key={w.id} className="text-right tabular-nums text-slate-700">
                          {b ? qty(b.on_hand) : "0"}
                        </td>
                      );
                    })}
                    <td className="whitespace-nowrap text-right font-semibold tabular-nums text-slate-900">
                      {qty(i.on_hand)}
                      {i.below_reorder && (
                        <span className="ml-2 rounded-full bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-800 ring-1 ring-inset ring-amber-200">
                          Low
                        </span>
                      )}
                    </td>
                    <td className="text-slate-500">{UNIT_LABEL[i.unit_code] ?? i.unit_code}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

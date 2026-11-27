"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { Manufacturer, ProductDetail } from "@/lib/catalogue";
import { apiPatch, describeError } from "@/lib/client";

const input = "mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 disabled:bg-slate-50 disabled:text-slate-500";

type Props = { product: ProductDetail; manufacturers: Manufacturer[]; canEdit: boolean; locked: boolean };

type Key = "model" | "mpn" | "sku" | "hsn_code" | "gtin" | "country_of_origin";

export default function ProductIdentity({ product, manufacturers, canEdit, locked }: Props) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const rows: [string, string | null][] = [
    ["Manufacturer", product.manufacturer?.name ?? null],
    ["Part number", product.mpn],
    ["SKU", product.sku],
    ["HSN code", product.hsn_code],
    ["Barcode (GTIN)", product.gtin],
    ["Country of origin", product.country_of_origin],
  ];

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const body: Record<string, string | null> = {};
    const keys: Key[] = ["model", "sku", "hsn_code", "gtin", "country_of_origin"];
    if (!locked) keys.push("mpn");
    for (const k of keys) {
      let v = String(form.get(k) ?? "").trim();
      if (k === "country_of_origin") v = v.toUpperCase();
      const next = v || null;
      if (next !== (product[k] ?? null)) body[k] = next;
    }
    if (!locked) {
      const m = String(form.get("manufacturer_id") ?? "") || null;
      if (m !== (product.manufacturer?.id ?? null)) body.manufacturer_id = m;
    }
    if (Object.keys(body).length === 0) return setEditing(false);
    setBusy(true);
    setError(null);
    const res = await apiPatch(`/catalogue/products/${product.id}`, body);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setEditing(false);
    router.refresh();
  }

  if (!editing) {
    return (
      <section className="mt-6">
        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
          {rows.map(([label, value]) => (
            <div key={label}>
              <dt className="text-slate-500">{label}</dt>
              <dd className={value ? "font-medium" : "text-slate-400"}>{value ?? "—"}</dd>
            </div>
          ))}
        </dl>
        {canEdit && (
          <button type="button" onClick={() => setEditing(true)} className="mt-3 text-sm text-brand hover:underline">
            Edit product details
          </button>
        )}
      </section>
    );
  }

  return (
    <form onSubmit={save} className="mt-6 grid gap-4 rounded-lg border border-slate-200 p-4 sm:grid-cols-2">
      {error && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 sm:col-span-2">{error}</p>}
      <label className="block text-sm sm:col-span-2">
        <span className="text-slate-700">Model name</span>
        <input name="model" required maxLength={200} defaultValue={product.model} className={input} />
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">Manufacturer</span>
        <select name="manufacturer_id" defaultValue={product.manufacturer?.id ?? ""} disabled={locked} className={input}>
          <option value="">No manufacturer</option>
          {manufacturers.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select>
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">Part number</span>
        <input name="mpn" maxLength={100} defaultValue={product.mpn ?? ""} disabled={locked} className={input} />
      </label>
      {locked && (
        <p className="text-xs text-slate-500 sm:col-span-2">
          Manufacturer and part number are locked because a version has been approved. Add a new product if they are wrong.
        </p>
      )}
      <label className="block text-sm">
        <span className="text-slate-700">SKU</span>
        <input name="sku" maxLength={100} defaultValue={product.sku ?? ""} className={input} />
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">HSN code</span>
        <input name="hsn_code" pattern="[0-9]{4,8}" title="4 to 8 digits" defaultValue={product.hsn_code ?? ""} className={input} />
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">Barcode (GTIN)</span>
        <input name="gtin" pattern="[0-9]{8,14}" title="8 to 14 digits" defaultValue={product.gtin ?? ""} className={input} />
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">Country of origin</span>
        <input name="country_of_origin" maxLength={2} pattern="[A-Za-z]{2}" defaultValue={product.country_of_origin ?? ""} className={input} />
      </label>
      <div className="flex gap-3 sm:col-span-2">
        <button type="submit" disabled={busy} className="rounded-md bg-brand px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50">
          {busy ? "Saving…" : "Save"}
        </button>
        <button type="button" onClick={() => setEditing(false)} className="rounded-md border border-slate-300 px-4 py-2 text-sm hover:bg-slate-50">
          Cancel
        </button>
      </div>
    </form>
  );
}

"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { Category, Manufacturer, ProductDetail } from "@/lib/catalogue";
import { apiPost, describeError, type ApiError } from "@/lib/client";

const input = "mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5";
const NEW = "__new__";

type Props = { categories: Category[]; manufacturers: Manufacturer[] };

/** Optional text field: blank means "not known" and is left out of the request. */
const opt = (v: FormDataEntryValue | null) => {
  const s = String(v ?? "").trim();
  return s ? s : undefined;
};

export default function NewProductForm({ categories, manufacturers }: Props) {
  const router = useRouter();
  const [makers, setMakers] = useState(manufacturers);
  const [maker, setMaker] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [existing, setExisting] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function addManufacturer(form: FormData): Promise<string | null> {
    const name = opt(form.get("new_manufacturer"));
    if (!name) {
      setError("Type the manufacturer's name.");
      return null;
    }
    const res = await apiPost<Manufacturer>("/catalogue/manufacturers", {
      name,
      country_code: opt(form.get("new_manufacturer_country"))?.toUpperCase(),
    });
    if (res.ok) {
      setMakers((prev) => [...prev, res.data].sort((a, b) => a.name.localeCompare(b.name)));
      setMaker(res.data.id);
      return res.data.id;
    }
    const dup = (res.error.details as { existing_manufacturer_id?: string } | undefined)?.existing_manufacturer_id;
    if (res.error.code === "duplicate_manufacturer" && dup) {
      setMaker(dup); // it already exists, so use that one
      return dup;
    }
    setError(describeError(res.error));
    return null;
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setExisting(null);
    setBusy(true);
    const form = new FormData(e.currentTarget);
    let manufacturerId: string | undefined = maker || undefined;
    if (maker === NEW) {
      const id = await addManufacturer(form);
      if (!id) return setBusy(false);
      manufacturerId = id;
    }
    const res = await apiPost<ProductDetail>("/catalogue/products", {
      category_code: form.get("category_code"),
      manufacturer_id: manufacturerId,
      model: String(form.get("model") ?? "").trim(),
      mpn: opt(form.get("mpn")),
      sku: opt(form.get("sku")),
      hsn_code: opt(form.get("hsn_code")),
      gtin: opt(form.get("gtin")),
      country_of_origin: opt(form.get("country_of_origin"))?.toUpperCase(),
    });
    if (res.ok) {
      router.push(`/app/catalogue/${res.data.id}`);
      return;
    }
    setBusy(false);
    setError(describeError(res.error));
    const d = res.error.details as { existing_product_id?: string } | undefined;
    if ((res.error as ApiError).code.startsWith("duplicate_") && d?.existing_product_id) setExisting(d.existing_product_id);
  }

  return (
    <form onSubmit={submit} className="mt-6 space-y-4">
      {error && (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
          {existing && (
            <> <Link href={`/app/catalogue/${existing}`} className="underline">Open the existing product</Link></>
          )}
        </p>
      )}
      <label className="block text-sm">
        <span className="text-slate-700">Category</span>
        <select name="category_code" required className={input} defaultValue="">
          <option value="" disabled>Choose a category</option>
          {categories.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
        </select>
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">Manufacturer</span>
        <select name="manufacturer_id" className={input} value={maker} onChange={(e) => setMaker(e.target.value)}>
          <option value="">No manufacturer (generic item)</option>
          {makers.map((m) => (
            <option key={m.id} value={m.id}>{m.name}{m.scope === "global" ? " (global)" : ""}</option>
          ))}
          <option value={NEW}>+ Add a new manufacturer</option>
        </select>
      </label>
      {maker === NEW && (
        <div className="grid gap-4 rounded-md border border-slate-200 p-3 sm:grid-cols-[1fr_10rem]">
          <label className="block text-sm">
            <span className="text-slate-700">New manufacturer name</span>
            <input name="new_manufacturer" maxLength={200} className={input} />
          </label>
          <label className="block text-sm">
            <span className="text-slate-700">Country (2 letters)</span>
            <input name="new_manufacturer_country" maxLength={2} pattern="[A-Za-z]{2}" placeholder="IN" className={input} />
          </label>
        </div>
      )}
      <label className="block text-sm">
        <span className="text-slate-700">Model name</span>
        <input name="model" required maxLength={200} placeholder="e.g. TOPCon 580W bifacial" className={input} />
      </label>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="block text-sm">
          <span className="text-slate-700">Manufacturer part number</span>
          <input name="mpn" maxLength={100} className={input} />
          <span className="text-xs text-slate-500">Needs a manufacturer. Locked once approved.</span>
        </label>
        <label className="block text-sm">
          <span className="text-slate-700">Your SKU</span>
          <input name="sku" maxLength={100} className={input} />
        </label>
        <label className="block text-sm">
          <span className="text-slate-700">HSN code</span>
          <input name="hsn_code" inputMode="numeric" pattern="[0-9]{4,8}" title="4 to 8 digits" className={input} />
        </label>
        <label className="block text-sm">
          <span className="text-slate-700">Barcode (GTIN)</span>
          <input name="gtin" inputMode="numeric" pattern="[0-9]{8,14}" title="8 to 14 digits" className={input} />
        </label>
        <label className="block text-sm">
          <span className="text-slate-700">Country of origin (2 letters)</span>
          <input name="country_of_origin" maxLength={2} pattern="[A-Za-z]{2}" placeholder="IN" className={input} />
        </label>
      </div>
      <button type="submit" disabled={busy} className="rounded-md bg-brand px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50">
        {busy ? "Saving…" : "Create product"}
      </button>
    </form>
  );
}

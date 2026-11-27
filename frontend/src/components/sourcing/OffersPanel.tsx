"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { apiGet, apiPatch, apiPost, describeError } from "@/lib/client";
import {
  AVAILABILITY_LABEL,
  STATE_LABEL,
  formatPrice,
  shortDate,
  type Offer,
  type Supplier,
} from "@/lib/sourcing";

const input = "mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5";
const PRICE = "^[0-9]{1,12}(\\.[0-9]{1,6})?$";

type Props = { productId: string; offers: Offer[]; suppliers: Supplier[]; canEdit: boolean };

const today = () => new Date().toLocaleDateString("en-CA"); // yyyy-mm-dd in local time

/** A date picked in the form: today means "from now"; other days start at local midnight. */
function startOf(day: string): string | undefined {
  return !day || day === today() ? undefined : new Date(`${day}T00:00:00`).toISOString();
}

const opt = (v: FormDataEntryValue | null) => String(v ?? "").trim() || undefined;

export default function OffersPanel({ productId, offers, suppliers, canEdit }: Props) {
  const router = useRouter();
  const [adding, setAdding] = useState(false);
  const [repricing, setRepricing] = useState<string | null>(null);
  const [history, setHistory] = useState<Record<string, Offer[]>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(p: Promise<{ ok: boolean; error?: { code: string; message: string; details?: unknown } }>) {
    setBusy(true);
    setError(null);
    const res = await p;
    setBusy(false);
    if (!res.ok && res.error) {
      setError(describeError(res.error));
      return false;
    }
    router.refresh();
    return true;
  }

  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const until = opt(f.get("valid_to"));
    const ok = await run(
      apiPost("/sourcing/offers", {
        supplier_id: f.get("supplier_id"),
        product_id: productId,
        region_code: String(f.get("region_code") ?? "").trim().toUpperCase(),
        currency_code: String(f.get("currency_code") ?? "").trim().toUpperCase(),
        unit_price: String(f.get("unit_price") ?? "").trim(),
        tax_included: f.get("tax_included") === "on",
        moq: opt(f.get("moq")),
        lead_time_days: opt(f.get("lead_time_days")) ? Number(f.get("lead_time_days")) : undefined,
        availability_status: f.get("availability_status"),
        source: String(f.get("source") ?? "").trim(),
        supplier_sku: opt(f.get("supplier_sku")),
        valid_from: startOf(String(f.get("valid_from") ?? "")),
        valid_to: until ? new Date(`${until}T23:59:59`).toISOString() : undefined,
      }),
    );
    if (ok) setAdding(false);
  }

  async function reprice(e: FormEvent<HTMLFormElement>, o: Offer) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const ok = await run(
      apiPost(`/sourcing/offers/${o.id}/replace`, {
        unit_price: String(f.get("unit_price") ?? "").trim(),
        source: String(f.get("source") ?? "").trim(),
        valid_from: startOf(String(f.get("valid_from") ?? "")),
      }),
    );
    if (ok) setRepricing(null);
  }

  async function toggleHistory(o: Offer) {
    if (history[o.id]) {
      const next = { ...history };
      delete next[o.id];
      return setHistory(next);
    }
    const res = await apiGet<Offer[]>(`/sourcing/offers/${o.id}/history`);
    if (!res.ok) return setError(describeError(res.error));
    setHistory({ ...history, [o.id]: res.data });
  }

  const activeSuppliers = suppliers.filter((s) => s.status === "active");

  return (
    <section className="mt-10">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">Supplier prices</h2>
        {canEdit && !adding && (
          <button type="button" onClick={() => setAdding(true)} className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50">
            Add price
          </button>
        )}
      </div>
      <p className="mt-1 text-sm text-slate-500">Prices are private to your company and never change the technical specification.</p>
      {error && <p role="alert" className="mt-3 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

      {adding &&
        (activeSuppliers.length === 0 ? (
          <p className="mt-3 text-sm text-slate-600">
            Add a supplier first on the <Link href="/app/suppliers" className="text-brand underline">Suppliers</Link> page.
          </p>
        ) : (
          <form onSubmit={add} className="mt-4 grid gap-3 rounded-lg border border-slate-200 p-4 sm:grid-cols-4">
            <label className="block text-sm sm:col-span-2">
              <span className="text-slate-700">Supplier</span>
              <select name="supplier_id" required defaultValue="" className={input}>
                <option value="" disabled>Choose a supplier</option>
                {activeSuppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </label>
            <label className="block text-sm">
              <span className="text-slate-700">Region</span>
              <input name="region_code" required defaultValue="IN" pattern="[A-Za-z]{2}(-[A-Za-z0-9]{1,3})?" title="Country, or country-state such as IN-GJ" className={input} />
            </label>
            <label className="block text-sm">
              <span className="text-slate-700">Currency</span>
              <input name="currency_code" required defaultValue="INR" pattern="[A-Za-z]{3}" className={input} />
            </label>
            <label className="block text-sm">
              <span className="text-slate-700">Unit price</span>
              <input name="unit_price" required inputMode="decimal" pattern={PRICE} title="A number with up to 6 decimals" className={input} />
            </label>
            <label className="flex items-end gap-2 pb-2 text-sm">
              <input type="checkbox" name="tax_included" />
              <span className="text-slate-700">Price includes GST/tax</span>
            </label>
            <label className="block text-sm">
              <span className="text-slate-700">Minimum order qty</span>
              <input name="moq" inputMode="decimal" pattern="^[0-9]{1,14}(\.[0-9]{1,4})?$" className={input} />
            </label>
            <label className="block text-sm">
              <span className="text-slate-700">Lead time (days)</span>
              <input name="lead_time_days" type="number" min={0} max={3650} step={1} className={input} />
            </label>
            <label className="block text-sm">
              <span className="text-slate-700">Availability</span>
              <select name="availability_status" defaultValue="unknown" className={input}>
                {Object.entries(AVAILABILITY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
            <label className="block text-sm">
              <span className="text-slate-700">Valid from</span>
              <input name="valid_from" type="date" defaultValue={today()} className={input} />
            </label>
            <label className="block text-sm">
              <span className="text-slate-700">Valid until (optional)</span>
              <input name="valid_to" type="date" className={input} />
            </label>
            <label className="block text-sm">
              <span className="text-slate-700">Supplier&apos;s SKU</span>
              <input name="supplier_sku" maxLength={100} className={input} />
            </label>
            <label className="block text-sm sm:col-span-4">
              <span className="text-slate-700">Source of this price</span>
              <input name="source" required maxLength={500} placeholder="e.g. Quote Q-1042 from Rahul, 27 Nov" className={input} />
            </label>
            <div className="flex gap-3 sm:col-span-4">
              <button type="submit" disabled={busy} className="rounded-md bg-brand px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50">
                {busy ? "Saving…" : "Save price"}
              </button>
              <button type="button" onClick={() => setAdding(false)} className="rounded-md border border-slate-300 px-4 py-2 text-sm hover:bg-slate-50">
                Cancel
              </button>
            </div>
          </form>
        ))}

      {offers.length === 0 ? (
        <p className="mt-3 text-slate-600">No current prices for this product.</p>
      ) : (
        <ul className="mt-4 divide-y divide-slate-200 rounded-lg border border-slate-200">
          {offers.map((o) => (
            <li key={o.id} className="px-4 py-3 text-sm">
              <div className="flex flex-wrap items-baseline justify-between gap-3">
                <div>
                  <Link href={`/app/suppliers/${o.supplier.id}`} className="font-medium text-brand hover:underline">{o.supplier.name}</Link>
                  <span className="ml-2 text-slate-500">{o.region_code}</span>
                  {o.state !== "current" && (
                    <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800">
                      {STATE_LABEL[o.state]} {shortDate(o.valid_from)}
                    </span>
                  )}
                </div>
                <div className="text-right">
                  <span className="text-base font-semibold">{formatPrice(o.unit_price, o.currency_code)}</span>
                  <span className="ml-1 text-xs text-slate-500">{o.tax_included ? "incl. tax" : "excl. tax"}</span>
                </div>
              </div>
              <p className="mt-1 text-slate-600">
                {AVAILABILITY_LABEL[o.availability_status] ?? o.availability_status}
                {o.lead_time_days !== null && ` · ${o.lead_time_days} days lead time`}
                {o.moq && ` · min. order ${o.moq}`}
                {` · valid ${o.valid_to ? `until ${shortDate(o.valid_to)}` : "with no end date"}`}
              </p>
              <p className="text-slate-500">Source: {o.source}{o.supplier_sku && ` · supplier SKU ${o.supplier_sku}`}</p>
              <div className="mt-2 flex flex-wrap gap-4">
                {canEdit && !o.replaced_by_offer_id && (
                  <button type="button" onClick={() => setRepricing(repricing === o.id ? null : o.id)} className="text-brand hover:underline">
                    New price
                  </button>
                )}
                {canEdit && o.state === "current" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => run(apiPatch(`/sourcing/offers/${o.id}`, { valid_to: new Date().toISOString() }))}
                    className="text-slate-600 hover:underline disabled:opacity-50"
                  >
                    End now
                  </button>
                )}
                {o.replaces_offer_id && (
                  <button type="button" onClick={() => toggleHistory(o)} className="text-slate-600 hover:underline">
                    {history[o.id] ? "Hide price history" : "Price history"}
                  </button>
                )}
              </div>
              {repricing === o.id && (
                <form onSubmit={(e) => reprice(e, o)} className="mt-3 grid gap-3 rounded-md bg-slate-50 p-3 sm:grid-cols-4">
                  <label className="block">
                    <span className="text-slate-700">New unit price ({o.currency_code})</span>
                    <input name="unit_price" required inputMode="decimal" pattern={PRICE} className={input} />
                  </label>
                  <label className="block">
                    <span className="text-slate-700">From</span>
                    <input name="valid_from" type="date" defaultValue={today()} className={input} />
                  </label>
                  <label className="block sm:col-span-2">
                    <span className="text-slate-700">Source</span>
                    <input name="source" required maxLength={500} placeholder="e.g. Revised quote Q-1042/2" className={input} />
                  </label>
                  <div className="sm:col-span-4">
                    <button type="submit" disabled={busy} className="rounded-md bg-brand px-3 py-1.5 font-medium text-white hover:opacity-90 disabled:opacity-50">
                      Save new price
                    </button>
                    <span className="ml-3 text-slate-500">The current price ends when the new one starts.</span>
                  </div>
                </form>
              )}
              {history[o.id] && (
                <ol className="mt-3 space-y-1 border-l-2 border-slate-200 pl-3 text-slate-600">
                  {history[o.id].map((h) => (
                    <li key={h.id}>
                      <span className="font-medium text-slate-800">{formatPrice(h.unit_price, h.currency_code)}</span>
                      {` from ${shortDate(h.valid_from)}`}
                      {h.valid_to && ` to ${shortDate(h.valid_to)}`}
                      {` · ${STATE_LABEL[h.state]} · ${h.source}`}
                    </li>
                  ))}
                </ol>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

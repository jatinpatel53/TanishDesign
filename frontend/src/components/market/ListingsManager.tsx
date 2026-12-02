"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import ProductPicker from "@/components/market/ProductPicker";
import EmptyState from "@/components/ui/EmptyState";
import { apiPatch, apiPost, describeError } from "@/lib/client";
import { GST_RATES, type ProductRef, type SupplierListing, badge, inr, pct, qty } from "@/lib/market";

const blank = { unit_price: "", gst_rate_bps: "1800", min_order_qty: "1", stock_qty: "", lead_time_days: "", note: "" };
const orNull = (v: string) => (v.trim() === "" ? null : v.trim());

/** The supplier's own products and prices. Buyers see these prices with the platform margin
 *  added; other suppliers never see them. */
export default function ListingsManager({ initial, canSell, approved }: { initial: SupplierListing[]; canSell: boolean; approved: boolean }) {
  const router = useRouter();
  const [product, setProduct] = useState<ProductRef | null>(null);
  const [f, setF] = useState(blank);
  const [editing, setEditing] = useState<string | null>(null);
  const [e2, setE2] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const done = (msg: string | null, err: Parameters<typeof describeError>[0] | null) => {
    setBusy(false);
    setError(err ? describeError(err) : null);
    setNotice(err ? null : msg);
    if (!err) router.refresh();
  };

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!product) return setError("Choose a product first.");
    setBusy(true);
    const res = await apiPost<SupplierListing>("/market/supplier/listings", {
      product_id: product.id,
      unit_price: f.unit_price.trim(),
      gst_rate_bps: Number(f.gst_rate_bps),
      min_order_qty: f.min_order_qty.trim() || "1",
      stock_qty: orNull(f.stock_qty),
      lead_time_days: f.lead_time_days.trim() ? Number(f.lead_time_days) : null,
      note: orNull(f.note),
    });
    if (res.ok) {
      setProduct(null);
      setF(blank);
    }
    done(`${product.description} is listed.`, res.ok ? null : res.error);
  }

  function startEdit(x: SupplierListing) {
    setEditing(x.id);
    setE2({
      unit_price: x.unit_price,
      gst_rate_bps: String(x.gst_rate_bps),
      min_order_qty: x.min_order_qty,
      stock_qty: x.stock_qty ?? "",
      lead_time_days: x.lead_time_days === null ? "" : String(x.lead_time_days),
      note: x.note ?? "",
    });
  }

  async function save(x: SupplierListing) {
    setBusy(true);
    const res = await apiPatch<SupplierListing>(`/market/supplier/listings/${x.id}`, {
      unit_price: e2.unit_price.trim(),
      gst_rate_bps: Number(e2.gst_rate_bps),
      min_order_qty: e2.min_order_qty.trim() || "1",
      stock_qty: orNull(e2.stock_qty),
      lead_time_days: e2.lead_time_days.trim() ? Number(e2.lead_time_days) : null,
      note: orNull(e2.note),
    });
    if (res.ok) setEditing(null);
    done("Saved. New orders use the new price; existing orders keep theirs.", res.ok ? null : res.error);
  }

  async function toggle(x: SupplierListing) {
    setBusy(true);
    const status = x.status === "active" ? "paused" : "active";
    const res = await apiPatch(`/market/supplier/listings/${x.id}`, { status });
    done(status === "paused" ? "Hidden from buyers." : "Shown to buyers again.", res.ok ? null : res.error);
  }

  const field = (st: typeof f, set: (v: typeof f) => void, k: keyof typeof f) => ({
    value: st[k],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => set({ ...st, [k]: e.target.value }),
  });

  return (
    <div className="space-y-5">
      {error && <p role="alert" className="alert-error">{error}</p>}
      {notice && <p role="status" className="alert-success">{notice}</p>}

      {canSell && approved && (
        <form onSubmit={add} className="card card-body space-y-4">
          <h2 className="section-title">List a product</h2>
          {product ? (
            <p className="flex items-center gap-2 text-sm">
              <span className="font-medium text-slate-900">{product.description}</span>
              <button type="button" className="link" onClick={() => setProduct(null)}>
                change
              </button>
            </p>
          ) : (
            <ProductPicker path="/market/supplier/products" onPick={setProduct} exclude={initial.map((x) => x.product.id)} />
          )}
          <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <label className="field-label">
              Your price per unit (₹, before GST)
              <input required inputMode="decimal" {...field(f, setF, "unit_price")} className="input" />
            </label>
            <label className="field-label">
              GST rate
              <select {...field(f, setF, "gst_rate_bps")} className="input">
                {GST_RATES.map((r) => (
                  <option key={r} value={r}>
                    {pct(r)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field-label">
              Minimum order
              <input inputMode="decimal" {...field(f, setF, "min_order_qty")} className="input" />
            </label>
            <label className="field-label">
              In stock (optional)
              <input inputMode="decimal" {...field(f, setF, "stock_qty")} className="input" />
            </label>
            <label className="field-label">
              Dispatch in (days)
              <input type="number" min={0} max={365} {...field(f, setF, "lead_time_days")} className="input" />
            </label>
            <label className="field-label">
              Note (optional)
              <input maxLength={1000} {...field(f, setF, "note")} className="input" placeholder="Warranty, freight…" />
            </label>
          </fieldset>
          <button type="submit" disabled={busy || !product} className="btn btn-primary">
            {busy ? "Saving…" : "List product"}
          </button>
        </form>
      )}

      {initial.length === 0 ? (
        <EmptyState icon="tag" title="No products listed yet">
          {approved ? "List catalogue products with your price, and buyers can order them." : "You can list products once Tanish Solar Design approves your account."}
        </EmptyState>
      ) : (
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Product</th>
                <th className="text-right">Your price</th>
                <th>GST</th>
                <th className="text-right">Min. order</th>
                <th className="text-right">Stock</th>
                <th>Dispatch</th>
                <th>Status</th>
                {canSell && <th />}
              </tr>
            </thead>
            <tbody>
              {initial.map((x) =>
                editing === x.id ? (
                  <tr key={x.id}>
                    <td className="font-medium">{x.product.description}</td>
                    <td><input aria-label="Price" {...field(e2, setE2, "unit_price")} className="input w-28 text-right" /></td>
                    <td>
                      <select aria-label="GST" {...field(e2, setE2, "gst_rate_bps")} className="input w-24">
                        {GST_RATES.map((r) => (
                          <option key={r} value={r}>{pct(r)}</option>
                        ))}
                      </select>
                    </td>
                    <td><input aria-label="Minimum order" {...field(e2, setE2, "min_order_qty")} className="input w-20 text-right" /></td>
                    <td><input aria-label="Stock" {...field(e2, setE2, "stock_qty")} className="input w-20 text-right" /></td>
                    <td><input aria-label="Dispatch days" {...field(e2, setE2, "lead_time_days")} className="input w-16" /></td>
                    <td />
                    <td className="whitespace-nowrap">
                      <button type="button" disabled={busy} className="btn btn-primary btn-sm" onClick={() => save(x)}>Save</button>
                      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(null)}>Cancel</button>
                    </td>
                  </tr>
                ) : (
                  <tr key={x.id}>
                    <td>
                      <span className="font-medium text-slate-900">{x.product.description}</span>
                      {x.note && <span className="block text-xs text-slate-500">{x.note}</span>}
                    </td>
                    <td className="text-right tabular-nums">{inr(x.unit_price)}</td>
                    <td>{pct(x.gst_rate_bps)}</td>
                    <td className="text-right tabular-nums">{qty(x.min_order_qty)}</td>
                    <td className="text-right tabular-nums">{x.stock_qty === null ? "—" : qty(x.stock_qty)}</td>
                    <td>{x.lead_time_days === null ? "—" : `${x.lead_time_days} days`}</td>
                    <td>
                      <span className={`${badge} ${x.status === "active" ? "bg-emerald-50 text-emerald-800 ring-emerald-200" : "bg-slate-100 text-slate-600 ring-slate-200"}`}>
                        {x.status === "active" ? "Shown" : "Hidden"}
                      </span>
                    </td>
                    {canSell && (
                      <td className="whitespace-nowrap">
                        <button type="button" disabled={busy} className="btn btn-ghost btn-sm" onClick={() => startEdit(x)}>Edit</button>
                        <button type="button" disabled={busy} className="btn btn-ghost btn-sm" onClick={() => toggle(x)}>
                          {x.status === "active" ? "Hide" : "Show"}
                        </button>
                      </td>
                    )}
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import ProductPicker from "@/components/market/ProductPicker";
import Icon from "@/components/ui/Icon";
import { apiPost, describeError } from "@/lib/client";
import type { BuyerRfqDetail, DirectoryEntry, ProductRef } from "@/lib/market";

type Line = { product: ProductRef; quantity: string; note: string };

const inDays = (d: number) => {
  const t = new Date(Date.now() + d * 864e5);
  t.setMinutes(0, 0, 0);
  return new Date(t.getTime() - t.getTimezoneOffset() * 6e4).toISOString().slice(0, 16);
};

/** A request for quotation: products and quantities, where to deliver, and which suppliers. */
export default function RfqForm({ suppliers }: { suppliers: DirectoryEntry[] }) {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [location, setLocation] = useState("");
  const [neededBy, setNeededBy] = useState("");
  const [closes, setCloses] = useState(() => inDays(3));
  const [note, setNote] = useState("");
  const [lines, setLines] = useState<Line[]>([]);
  const [everyone, setEveryone] = useState(true);
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (lines.length === 0) return setError("Add at least one product.");
    if (!everyone && chosen.length === 0) return setError("Choose at least one supplier, or invite all approved suppliers.");
    setBusy(true);
    const res = await apiPost<BuyerRfqDetail>("/market/rfqs", {
      title: title.trim(),
      delivery_location: location.trim(),
      needed_by: neededBy || null,
      closes_at: new Date(closes).toISOString(),
      note: note.trim() || null,
      lines: lines.map((l) => ({ product_id: l.product.id, quantity: l.quantity.trim(), note: l.note.trim() || null })),
      supplier_ids: everyone ? null : chosen,
    });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    router.push(`/app/market/rfqs/${res.data.id}`);
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      {error && <p role="alert" className="alert-error">{error}</p>}
      <fieldset disabled={busy} className="card card-body grid gap-4 sm:grid-cols-2">
        <label className="field-label sm:col-span-2">
          Title
          <input required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} className="input" placeholder="100 kW rooftop, Vadodara" />
        </label>
        <label className="field-label">
          Deliver to (city, state, PIN)
          <input required maxLength={200} value={location} onChange={(e) => setLocation(e.target.value)} className="input" />
        </label>
        <label className="field-label">
          Needed by (optional)
          <input type="date" value={neededBy} onChange={(e) => setNeededBy(e.target.value)} className="input" />
        </label>
        <label className="field-label">
          Suppliers answer by
          <input type="datetime-local" required value={closes} onChange={(e) => setCloses(e.target.value)} className="input" />
        </label>
        <label className="field-label sm:col-span-2">
          Note to suppliers (optional)
          <textarea rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} className="input" placeholder="Brands you accept, freight terms, site access…" />
        </label>
      </fieldset>

      <section className="card card-body space-y-3">
        <h2 className="section-title">Products</h2>
        {lines.length > 0 && (
          <ul className="divide-y divide-slate-100">
            {lines.map((l, i) => (
              <li key={l.product.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                <span className="min-w-0 flex-1 font-medium text-slate-900">{l.product.description}</span>
                <input
                  aria-label="Quantity"
                  required
                  inputMode="decimal"
                  value={l.quantity}
                  onChange={(e) => setLines(lines.map((x, j) => (j === i ? { ...x, quantity: e.target.value } : x)))}
                  className="input w-24 text-right"
                />
                <input
                  aria-label="Line note"
                  maxLength={500}
                  value={l.note}
                  placeholder="Note"
                  onChange={(e) => setLines(lines.map((x, j) => (j === i ? { ...x, note: e.target.value } : x)))}
                  className="input w-48"
                />
                <button type="button" aria-label="Remove" className="btn btn-ghost btn-sm" onClick={() => setLines(lines.filter((_, j) => j !== i))}>
                  <Icon name="close" className="h-4 w-4" />
                </button>
              </li>
            ))}
          </ul>
        )}
        <ProductPicker
          path="/market/products"
          label="Add a product from the catalogue"
          exclude={lines.map((l) => l.product.id)}
          onPick={(p) => setLines([...lines, { product: p, quantity: "1", note: "" }])}
        />
      </section>

      <section className="card card-body space-y-3">
        <h2 className="section-title">Invite suppliers</h2>
        <label className="flex items-center gap-2 text-sm">
          <input type="radio" checked={everyone} onChange={() => setEveryone(true)} /> All approved suppliers ({suppliers.length})
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="radio" checked={!everyone} onChange={() => setEveryone(false)} /> Only the suppliers I choose
        </label>
        {!everyone && (
          <ul className="grid gap-2 sm:grid-cols-2">
            {suppliers.map((s) => (
              <li key={s.id}>
                <label className="flex items-start gap-2 rounded-lg border border-slate-200 p-2 text-sm">
                  <input
                    type="checkbox"
                    checked={chosen.includes(s.id)}
                    onChange={(e) => setChosen(e.target.checked ? [...chosen, s.id] : chosen.filter((x) => x !== s.id))}
                  />
                  <span>
                    <span className="font-medium text-slate-900">{s.name}</span>
                    <span className="block text-xs text-slate-500">{s.about ?? `${s.listings} products listed`}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        )}
        <p className="text-xs text-slate-500">Suppliers see the products, quantities and delivery place, but not your company name until you order.</p>
      </section>

      <button type="submit" disabled={busy} className="btn btn-primary">
        {busy ? "Sending…" : "Send quote request"}
      </button>
    </form>
  );
}

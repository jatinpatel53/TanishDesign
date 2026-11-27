"use client";

import { useState, type FormEvent } from "react";

import { apiCall, describeError, type Result } from "@/lib/client";
import type { Supplier } from "@/lib/sourcing";

const input = "mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5";

type Props = { supplier?: Supplier; onSaved: (s: Supplier) => void; onCancel?: () => void };

const FIELDS = ["name", "country_code", "gstin", "contact_email", "phone", "website_url", "notes"] as const;

/** Create a supplier, or edit one when `supplier` is given. Blank optional fields are cleared. */
export default function SupplierForm({ supplier, onSaved, onCancel }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const el = e.currentTarget;
    const form = new FormData(el);
    const body: Record<string, string | null> = {};
    for (const f of FIELDS) {
      let v = String(form.get(f) ?? "").trim();
      if (f === "country_code" || f === "gstin") v = v.toUpperCase();
      if (supplier) {
        if ((v || null) !== (supplier[f] ?? null)) body[f] = v || null;
      } else if (v) {
        body[f] = v;
      }
    }
    if (supplier && Object.keys(body).length === 0) return onCancel?.();
    setBusy(true);
    setError(null);
    const res: Result<Supplier> = supplier
      ? await apiCall<Supplier>("PATCH", `/sourcing/suppliers/${supplier.id}`, body)
      : await apiCall<Supplier>("POST", "/sourcing/suppliers", body);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    if (!supplier) el.reset();
    onSaved(res.data);
  }

  return (
    <form onSubmit={submit} className="grid gap-3 rounded-lg border border-slate-200 p-4 sm:grid-cols-3">
      {error && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 sm:col-span-3">{error}</p>}
      <label className="block text-sm sm:col-span-2">
        <span className="text-slate-700">Supplier name</span>
        <input name="name" required maxLength={200} defaultValue={supplier?.name} className={input} />
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">Country (2 letters)</span>
        <input name="country_code" maxLength={2} pattern="[A-Za-z]{2}" placeholder="IN" defaultValue={supplier?.country_code ?? ""} className={input} />
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">GSTIN</span>
        <input name="gstin" maxLength={15} pattern="[0-9A-Za-z]{15}" title="15 letters and digits" defaultValue={supplier?.gstin ?? ""} className={input} />
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">Email</span>
        <input name="contact_email" type="email" maxLength={320} defaultValue={supplier?.contact_email ?? ""} className={input} />
      </label>
      <label className="block text-sm">
        <span className="text-slate-700">Phone</span>
        <input name="phone" type="tel" maxLength={40} defaultValue={supplier?.phone ?? ""} className={input} />
      </label>
      <label className="block text-sm sm:col-span-3">
        <span className="text-slate-700">Website</span>
        <input name="website_url" type="url" maxLength={500} placeholder="https://" defaultValue={supplier?.website_url ?? ""} className={input} />
      </label>
      <label className="block text-sm sm:col-span-3">
        <span className="text-slate-700">Notes</span>
        <textarea name="notes" rows={2} maxLength={2000} defaultValue={supplier?.notes ?? ""} className={input} />
      </label>
      <div className="flex gap-3 sm:col-span-3">
        <button type="submit" disabled={busy} className="rounded-md bg-brand px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50">
          {busy ? "Saving…" : supplier ? "Save" : "Add supplier"}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className="rounded-md border border-slate-300 px-4 py-2 text-sm hover:bg-slate-50">
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}

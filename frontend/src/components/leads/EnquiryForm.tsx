"use client";

import { useState } from "react";

import { describeError, type ApiError } from "@/lib/client";
import { CUSTOMER_TYPE_LABEL, type CustomerType } from "@/lib/crm";

/** The public form a visitor fills in. No sign-in; posts to /api/v1/public/lead-forms/<key>. */
export default function EnquiryForm({ formKey, company }: { formKey: string; company: string }) {
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const get = (k: string) => String(data.get(k) ?? "").trim() || null;
    const body = {
      name: get("name"),
      phone: get("phone"),
      email: get("email"),
      city: get("city"),
      postal_code: get("postal_code"),
      customer_type: get("customer_type") ?? "residential",
      monthly_bill: get("monthly_bill")?.replaceAll(",", "") ?? null,
      message: get("message"),
      website: get("website"),
    };
    setBusy(true);
    setError(null);
    const res = await fetch(`/api/v1/public/lead-forms/${encodeURIComponent(formKey)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).catch(() => null);
    setBusy(false);
    if (res?.ok) return setSent(true);
    const err = (await res?.json().catch(() => null)) as ApiError | null;
    setError(err ? describeError(err) : "Could not send. Check your connection and try again.");
  }

  if (sent) {
    return (
      <div className="card card-body text-center">
        <p className="text-lg font-semibold text-slate-900">Thank you!</p>
        <p className="mt-1 text-slate-600">{company} has your details and will call you soon.</p>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="card card-body space-y-4">
      {error && <p role="alert" className="alert-error">{error}</p>}
      <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2">
        <label className="field-label sm:col-span-2">
          Your name
          <input name="name" required maxLength={200} autoComplete="name" className="input" />
        </label>
        <label className="field-label">
          Mobile number
          <input name="phone" type="tel" required maxLength={40} pattern="[0-9+()\-. ]{5,40}" autoComplete="tel" className="input" placeholder="98765 43210" />
        </label>
        <label className="field-label">
          Email (optional)
          <input name="email" type="email" maxLength={320} autoComplete="email" className="input" />
        </label>
        <label className="field-label">
          City
          <input name="city" maxLength={100} autoComplete="address-level2" className="input" />
        </label>
        <label className="field-label">
          PIN code
          <input name="postal_code" maxLength={20} inputMode="numeric" autoComplete="postal-code" className="input" />
        </label>
        <label className="field-label">
          For
          <select name="customer_type" defaultValue="residential" className="input">
            {(Object.keys(CUSTOMER_TYPE_LABEL) as CustomerType[]).map((t) => (
              <option key={t} value={t}>{t === "residential" ? "My home" : CUSTOMER_TYPE_LABEL[t]}</option>
            ))}
          </select>
        </label>
        <label className="field-label">
          Monthly electricity bill (₹, optional)
          <input name="monthly_bill" inputMode="decimal" maxLength={15} className="input" placeholder="e.g. 3000" />
        </label>
        <label className="field-label sm:col-span-2">
          Message (optional)
          <textarea name="message" rows={3} maxLength={2000} className="input" placeholder="Roof size, timeline, questions about subsidy…" />
        </label>
        {/* Honeypot for bots; hidden from people and screen readers. */}
        <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
          <label>
            Website
            <input name="website" tabIndex={-1} autoComplete="off" />
          </label>
        </div>
      </fieldset>
      <button type="submit" disabled={busy} className="btn btn-primary w-full">
        {busy ? "Sending…" : "Request a call back"}
      </button>
      <p className="text-center text-xs text-slate-500">Your details go only to {company}, to contact you about solar.</p>
    </form>
  );
}

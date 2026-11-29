"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import Icon from "@/components/ui/Icon";
import { apiCall, describeError, type ApiError } from "@/lib/client";
import {
  CUSTOMER_TYPE_HINT,
  CUSTOMER_TYPE_LABEL,
  INDIAN_STATES,
  type Customer,
  type CustomerType,
} from "@/lib/crm";

type Props = { customer?: Customer; onSaved?: (c: Customer) => void; onCancel?: () => void };

const TEXT_FIELDS = [
  "name",
  "email",
  "phone",
  "gstin",
  "address_line1",
  "address_line2",
  "city",
  "region",
  "postal_code",
  "notes",
] as const;
const TYPES = Object.keys(CUSTOMER_TYPE_LABEL) as CustomerType[];

type Duplicate = { id: string; name: string };

/** Create a customer (with an optional main contact), or edit one when `customer` is given. */
export default function CustomerForm({ customer, onSaved, onCancel }: Props) {
  const router = useRouter();
  const [type, setType] = useState<CustomerType>(customer?.customer_type ?? "residential");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [duplicate, setDuplicate] = useState<Duplicate | null>(null);
  const isPerson = type === "residential";

  async function save(form: HTMLFormElement, force: boolean) {
    const data = new FormData(form);
    const body: Record<string, unknown> = {};
    for (const f of TEXT_FIELDS) {
      let v = String(data.get(f) ?? "").trim();
      if (f === "gstin") v = v.toUpperCase().replaceAll(" ", "");
      if (customer) {
        if ((v || null) !== (customer[f] ?? null)) body[f] = v || null;
      } else if (v) {
        body[f] = v;
      }
    }
    if (!customer || type !== customer.customer_type) body.customer_type = type;
    if (!customer) {
      const cname = String(data.get("contact_name") ?? "").trim();
      if (cname) {
        const contact: Record<string, string> = { name: cname };
        for (const [k, f] of [["designation", "contact_designation"], ["email", "contact_email"], ["phone", "contact_phone"]]) {
          const v = String(data.get(f) ?? "").trim();
          if (v) contact[k] = v;
        }
        body.primary_contact = contact;
      }
    }
    if (customer && Object.keys(body).length === 0) return onCancel?.();
    setBusy(true);
    setError(null);
    setDuplicate(null);
    const q = force ? "?force=true" : "";
    const res = customer
      ? await apiCall<Customer>("PATCH", `/customers/${customer.id}${q}`, body)
      : await apiCall<Customer>("POST", `/customers${q}`, body);
    setBusy(false);
    if (!res.ok) {
      const e: ApiError = res.error;
      if (e.code === "duplicate_customer" && e.details && typeof e.details === "object") {
        const d = e.details as { existing_customer_id: string; existing_customer_name: string };
        setDuplicate({ id: d.existing_customer_id, name: d.existing_customer_name });
        return;
      }
      return setError(describeError(e));
    }
    if (onSaved) onSaved(res.data);
    else router.push(`/app/customers/${res.data.id}`);
  }

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    void save(e.currentTarget, false);
  }

  return (
    <form onSubmit={submit} className="space-y-6" noValidate={false}>
      {error && <p role="alert" className="alert-error">{error}</p>}
      {duplicate && (
        <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          <p className="font-medium">This may be a customer you already have.</p>
          <p className="mt-1">
            <strong>{duplicate.name}</strong> already has this email or GSTIN.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Link href={`/app/customers/${duplicate.id}`} className="btn btn-secondary btn-sm">
              Open {duplicate.name}
            </Link>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={busy}
              onClick={(ev) => {
                const f = (ev.currentTarget as HTMLElement).closest("form");
                if (f) void save(f, true);
              }}
            >
              Save anyway
            </button>
          </div>
        </div>
      )}

      <section className="card card-body">
        <h2 className="section-title">Customer type</h2>
        <div className="mt-3 grid gap-2 sm:grid-cols-3 lg:grid-cols-5" role="radiogroup" aria-label="Customer type">
          {TYPES.map((t) => (
            <button
              key={t}
              type="button"
              role="radio"
              aria-checked={type === t}
              onClick={() => setType(t)}
              className={`rounded-lg border p-3 text-left transition ${
                type === t ? "border-brand bg-brand-soft ring-1 ring-brand" : "border-slate-200 hover:border-slate-300"
              }`}
            >
              <span className="block text-sm font-medium text-slate-900">{CUSTOMER_TYPE_LABEL[t]}</span>
              <span className="mt-0.5 block text-xs text-slate-500">{CUSTOMER_TYPE_HINT[t]}</span>
            </button>
          ))}
        </div>
      </section>

      <section className="card card-body grid gap-4 sm:grid-cols-2">
        <h2 className="section-title sm:col-span-2">{isPerson ? "Customer" : "Organization"}</h2>
        <label className="field-label sm:col-span-2">
          {isPerson ? "Full name or household" : "Organization name"}
          <input name="name" required maxLength={200} defaultValue={customer?.name} placeholder={isPerson ? "e.g. Ravi Sharma" : "e.g. Sunrise Textiles Pvt Ltd"} className="input" />
        </label>
        <label className="field-label">
          Phone
          <input name="phone" type="tel" maxLength={40} defaultValue={customer?.phone ?? ""} placeholder="+91 98765 43210" className="input" />
        </label>
        <label className="field-label">
          Email
          <input name="email" type="email" maxLength={320} defaultValue={customer?.email ?? ""} className="input" />
        </label>
        {!isPerson && (
          <label className="field-label">
            GSTIN
            <input name="gstin" maxLength={15} pattern="[0-9A-Za-z]{15}" title="15 letters and digits" defaultValue={customer?.gstin ?? ""} className="input uppercase" />
            <span className="hint">Printed on proposals and invoices.</span>
          </label>
        )}
        {isPerson && customer?.gstin && <input type="hidden" name="gstin" value={customer.gstin} />}
      </section>

      {!customer && (
        <section className="card card-body grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <h2 className="section-title">Main contact</h2>
            <p className="hint">Optional. The person you speak to. You can add more contacts later.</p>
          </div>
          <label className="field-label">
            Name
            <input name="contact_name" maxLength={200} className="input" />
          </label>
          <label className="field-label">
            Designation
            <input name="contact_designation" maxLength={100} placeholder={isPerson ? "e.g. Owner" : "e.g. Plant manager"} className="input" />
          </label>
          <label className="field-label">
            Phone
            <input name="contact_phone" type="tel" maxLength={40} className="input" />
          </label>
          <label className="field-label">
            Email
            <input name="contact_email" type="email" maxLength={320} className="input" />
          </label>
        </section>
      )}

      <section className="card card-body grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <h2 className="section-title">Billing address</h2>
          <p className="hint">The site address for the installation is added separately.</p>
        </div>
        <label className="field-label sm:col-span-2">
          Address line 1
          <input name="address_line1" maxLength={200} defaultValue={customer?.address_line1 ?? ""} className="input" />
        </label>
        <label className="field-label sm:col-span-2">
          Address line 2
          <input name="address_line2" maxLength={200} defaultValue={customer?.address_line2 ?? ""} className="input" />
        </label>
        <label className="field-label">
          City
          <input name="city" maxLength={100} defaultValue={customer?.city ?? ""} className="input" />
        </label>
        <label className="field-label">
          State
          <input name="region" maxLength={100} list="indian-states" defaultValue={customer?.region ?? ""} className="input" />
          <datalist id="indian-states">
            {INDIAN_STATES.map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
        </label>
        <label className="field-label">
          PIN code
          <input name="postal_code" maxLength={20} inputMode="numeric" defaultValue={customer?.postal_code ?? ""} className="input" />
        </label>
      </section>

      <section className="card card-body">
        <label className="field-label">
          Notes
          <textarea name="notes" rows={3} maxLength={4000} defaultValue={customer?.notes ?? ""} placeholder="How they found you, best time to call, anything useful for the team" className="input" />
        </label>
      </section>

      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={busy} className="btn btn-primary">
          <Icon name="check" className="h-4 w-4" />
          {busy ? "Saving…" : customer ? "Save changes" : "Add customer"}
        </button>
        {onCancel ? (
          <button type="button" onClick={onCancel} className="btn btn-secondary">
            Cancel
          </button>
        ) : (
          <Link href="/app/customers" className="btn btn-secondary">
            Cancel
          </Link>
        )}
      </div>
    </form>
  );
}

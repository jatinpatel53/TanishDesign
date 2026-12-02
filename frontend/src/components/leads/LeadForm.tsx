"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { apiCall, describeError } from "@/lib/client";
import { CUSTOMER_TYPE_LABEL, INDIAN_STATES, ROOF_TYPE_LABEL, type CustomerType, type RoofType } from "@/lib/crm";
import { fromLocalInput, type Lead, PRIORITY_LABEL, type Priority, SOURCE_LABEL, SOURCES, toLocalInput } from "@/lib/leads";
import { SYSTEM_TYPE_LABEL, type SystemType } from "@/lib/projects";

type Member = { user_id: string; full_name: string };
type Props = { lead?: Lead; members: Member[]; meId: string; onSaved?: (l: Lead) => void; onCancel?: () => void };

const TEXT = ["name", "company", "phone", "email", "address", "city", "region", "postal_code", "source_detail", "requirement"] as const;
const NUMBERS = ["capacity_kwp", "monthly_bill", "monthly_consumption_kwh", "estimated_value"] as const;
const CHOICES = ["customer_type", "source", "priority", "system_type", "roof_type"] as const;

/** Add a lead, or edit one when `lead` is given. Only changed fields are sent on edit. */
export default function LeadForm({ lead, members, meId, onSaved, onCancel }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [duplicate, setDuplicate] = useState<{ id: string; code: string } | null>(null);

  async function save(form: HTMLFormElement, force: boolean) {
    const data = new FormData(form);
    const body: Record<string, unknown> = {};
    const put = (k: string, v: unknown, old: unknown) => {
      if (!lead) {
        if (v !== null && v !== "") body[k] = v;
      } else if ((v ?? null) !== (old ?? null)) body[k] = v;
    };
    for (const f of TEXT) {
      const v = String(data.get(f) ?? "").trim();
      put(f, v || null, lead?.[f]);
    }
    for (const f of NUMBERS) {
      const v = String(data.get(f) ?? "").replaceAll(",", "").trim();
      put(f, v || null, lead?.[f]);
    }
    for (const f of CHOICES) {
      const v = String(data.get(f) ?? "");
      put(f, v || null, lead?.[f]);
    }
    const assignee = String(data.get("assigned_to") ?? "");
    put("assigned_to", assignee || null, lead?.assigned_to?.id);
    const follow = fromLocalInput(String(data.get("next_follow_up_at") ?? ""));
    if (!lead ? follow : toLocalInput(follow) !== toLocalInput(lead.next_follow_up_at)) body.next_follow_up_at = follow;
    if (lead && Object.keys(body).length === 0) return onCancel?.();

    setBusy(true);
    setError(null);
    setDuplicate(null);
    const q = force ? "?force=true" : "";
    const res = lead ? await apiCall<Lead>("PATCH", `/leads/${lead.id}${q}`, body) : await apiCall<Lead>("POST", `/leads${q}`, body);
    setBusy(false);
    if (!res.ok) {
      if (res.error.code === "duplicate_lead" && res.error.details && typeof res.error.details === "object") {
        const d = res.error.details as { existing_lead_id: string; existing_lead_code: string };
        return setDuplicate({ id: d.existing_lead_id, code: d.existing_lead_code });
      }
      return setError(describeError(res.error));
    }
    if (onSaved) onSaved(res.data);
    else router.push(`/app/leads/${res.data.id}`);
  }

  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    void save(e.currentTarget, false);
  }

  return (
    <form onSubmit={submit} className="space-y-6">
      {error && <p role="alert" className="alert-error">{error}</p>}
      {duplicate && (
        <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          <p className="font-medium">This person may already be a lead.</p>
          <p className="mt-1">{duplicate.code} is an open lead with this phone number or email.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Link href={`/app/leads/${duplicate.id}`} className="btn btn-secondary btn-sm">Open {duplicate.code}</Link>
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

      <fieldset disabled={busy} className="card card-body grid gap-4 sm:grid-cols-2">
        <legend className="section-title px-1">Who</legend>
        <label className="field-label">
          Name
          <input name="name" required maxLength={200} defaultValue={lead?.name ?? ""} className="input" placeholder="Person you speak to" autoFocus={!lead} />
        </label>
        <label className="field-label">
          Company (optional)
          <input name="company" maxLength={200} defaultValue={lead?.company ?? ""} className="input" placeholder="For a business, school or society" />
        </label>
        <label className="field-label">
          Mobile
          <input name="phone" type="tel" maxLength={40} pattern="[0-9+()\-. ]{5,40}" defaultValue={lead?.phone ?? ""} className="input" placeholder="+91 98765 43210" />
        </label>
        <label className="field-label">
          Email
          <input name="email" type="email" maxLength={320} defaultValue={lead?.email ?? ""} className="input" />
        </label>
        <label className="field-label sm:col-span-2">
          Address
          <input name="address" maxLength={500} defaultValue={lead?.address ?? ""} className="input" />
        </label>
        <label className="field-label">
          City
          <input name="city" maxLength={100} defaultValue={lead?.city ?? ""} className="input" />
        </label>
        <div className="grid grid-cols-2 gap-4">
          <label className="field-label">
            State
            <input name="region" list="lead-states" maxLength={100} defaultValue={lead?.region ?? ""} className="input" />
            <datalist id="lead-states">
              {INDIAN_STATES.map((s) => (
                <option key={s} value={s} />
              ))}
            </datalist>
          </label>
          <label className="field-label">
            PIN code
            <input name="postal_code" maxLength={20} inputMode="numeric" defaultValue={lead?.postal_code ?? ""} className="input" />
          </label>
        </div>
        <label className="field-label">
          Customer type
          <select name="customer_type" defaultValue={lead?.customer_type ?? "residential"} className="input">
            {(Object.keys(CUSTOMER_TYPE_LABEL) as CustomerType[]).map((t) => (
              <option key={t} value={t}>{CUSTOMER_TYPE_LABEL[t]}</option>
            ))}
          </select>
        </label>
      </fieldset>

      <fieldset disabled={busy} className="card card-body grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <legend className="section-title px-1">What they need</legend>
        <label className="field-label">
          System size (kWp)
          <input name="capacity_kwp" inputMode="decimal" defaultValue={lead?.capacity_kwp ?? ""} className="input" placeholder="e.g. 5" />
        </label>
        <label className="field-label">
          Monthly electricity bill (₹)
          <input name="monthly_bill" inputMode="decimal" defaultValue={lead?.monthly_bill ?? ""} className="input" />
        </label>
        <label className="field-label">
          Monthly units (kWh)
          <input name="monthly_consumption_kwh" inputMode="decimal" defaultValue={lead?.monthly_consumption_kwh ?? ""} className="input" />
        </label>
        <label className="field-label">
          System type
          <select name="system_type" defaultValue={lead?.system_type ?? ""} className="input">
            <option value="">Not known yet</option>
            {(Object.keys(SYSTEM_TYPE_LABEL) as SystemType[]).map((t) => (
              <option key={t} value={t}>{SYSTEM_TYPE_LABEL[t]}</option>
            ))}
          </select>
        </label>
        <label className="field-label">
          Roof
          <select name="roof_type" defaultValue={lead?.roof_type ?? ""} className="input">
            <option value="">Not known yet</option>
            {(Object.keys(ROOF_TYPE_LABEL) as RoofType[]).map((t) => (
              <option key={t} value={t}>{ROOF_TYPE_LABEL[t]}</option>
            ))}
          </select>
        </label>
        <label className="field-label">
          Expected deal value (₹)
          <input name="estimated_value" inputMode="decimal" defaultValue={lead?.estimated_value ?? ""} className="input" />
        </label>
        <label className="field-label sm:col-span-2 lg:col-span-3">
          Requirement and notes
          <textarea name="requirement" rows={3} maxLength={4000} defaultValue={lead?.requirement ?? ""} className="input" placeholder="Subsidy (PM Surya Ghar), net metering, battery backup, timeline…" />
        </label>
      </fieldset>

      <fieldset disabled={busy} className="card card-body grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <legend className="section-title px-1">Follow-up</legend>
        <label className="field-label">
          Source
          <select name="source" defaultValue={lead?.source ?? "phone_call"} className="input">
            {SOURCES.map((s) => (
              <option key={s} value={s}>{SOURCE_LABEL[s]}</option>
            ))}
          </select>
        </label>
        <label className="field-label">
          Source details (optional)
          <input name="source_detail" maxLength={200} defaultValue={lead?.source_detail ?? ""} className="input" placeholder="Who referred them, which campaign…" />
        </label>
        <label className="field-label">
          Priority
          <select name="priority" defaultValue={lead?.priority ?? "warm"} className="input">
            {(Object.keys(PRIORITY_LABEL) as Priority[]).map((p) => (
              <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>
            ))}
          </select>
        </label>
        <label className="field-label">
          Owner
          <select name="assigned_to" defaultValue={lead ? (lead.assigned_to?.id ?? "") : meId} className="input">
            <option value="">Nobody yet</option>
            {members.map((m) => (
              <option key={m.user_id} value={m.user_id}>{m.user_id === meId ? `${m.full_name} (me)` : m.full_name}</option>
            ))}
          </select>
        </label>
        <label className="field-label">
          Next follow-up (India time)
          <input name="next_follow_up_at" type="datetime-local" defaultValue={toLocalInput(lead?.next_follow_up_at ?? null)} className="input" />
        </label>
      </fieldset>

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className="btn btn-primary">
          {busy ? "Saving…" : lead ? "Save changes" : "Add lead"}
        </button>
        {onCancel && (
          <button type="button" className="btn btn-ghost" onClick={onCancel}>Cancel</button>
        )}
      </div>
    </form>
  );
}

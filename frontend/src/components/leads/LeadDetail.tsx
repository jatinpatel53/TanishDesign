"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { FollowUp, PriorityBadge, StageBadge } from "@/components/leads/LeadBadges";
import LeadForm from "@/components/leads/LeadForm";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { apiCall, apiPatch, apiPost, describeError, type ApiError } from "@/lib/client";
import { CUSTOMER_TYPE_LABEL, fmtDecimal, ROOF_TYPE_LABEL } from "@/lib/crm";
import {
  type Activity,
  ACTIVITY_LABEL,
  type ActivityKind,
  day,
  dueState,
  followUpPresets,
  fromLocalInput,
  type Lead,
  LOGGABLE,
  OPEN_STAGES,
  phoneDigits,
  rupees,
  SOURCE_LABEL,
  type Stage,
  STAGE_LABEL,
  when,
} from "@/lib/leads";
import { SYSTEM_TYPE_LABEL } from "@/lib/projects";

type Member = { user_id: string; full_name: string };
type Props = { initial: Lead; members: Member[]; meId: string; canEdit: boolean; canDelete: boolean };

function describe(a: Activity): { title: string; text: string | null } {
  const d = a.details as Record<string, string | null | undefined>;
  switch (a.kind) {
    case "created":
      return {
        title: d.via === "web_form" ? "Enquiry received through your form" : d.via === "import" ? "Imported from a file" : "Lead added",
        text: null,
      };
    case "stage_changed":
      return { title: `Moved from ${STAGE_LABEL[d.from as Stage] ?? d.from} to ${STAGE_LABEL[d.to as Stage] ?? d.to}`, text: a.body };
    case "assigned":
      return { title: d.to ? `Owner: ${d.to}` : "Owner removed", text: null };
    case "follow_up_set":
      return { title: d.at ? `Follow-up planned for ${when(d.at)}` : "Follow-up cleared", text: null };
    case "converted":
      return { title: `Converted into customer ${d.customer ?? ""}${d.project ? ` and project ${d.project}` : ""}`, text: null };
    case "enquired_again":
      return { title: "Sent another enquiry through your form", text: a.body };
    default:
      return { title: ACTIVITY_LABEL[a.kind] ?? a.kind, text: a.body };
  }
}

const KIND_ICON: Record<string, "phone" | "mail" | "users" | "map" | "file" | "activity"> = {
  call: "phone",
  whatsapp: "phone",
  email: "mail",
  meeting: "users",
  site_visit: "map",
  note: "file",
};

export default function LeadDetail({ initial, members, meId, canEdit, canDelete }: Props) {
  const router = useRouter();
  const [lead, setLead] = useState(initial);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [now] = useState(() => Date.now());
  // activity composer
  const [kind, setKind] = useState<ActivityKind>("call");
  const [body, setBody] = useState("");
  const [plan, setPlan] = useState("keep");
  const [custom, setCustom] = useState("");
  // lost / convert
  const [losing, setLosing] = useState(false);
  const [reason, setReason] = useState("");
  const [withProject, setWithProject] = useState(true);
  const [dupCustomer, setDupCustomer] = useState<{ id: string; name: string } | null>(null);

  const closed = lead.stage === "won" || lead.stage === "lost";
  const presets = followUpPresets(now);

  function done(res: { ok: true; data: Lead } | { ok: false; error: ApiError }, message?: string) {
    setBusy(false);
    if (!res.ok) {
      setNotice(null);
      return setError(describeError(res.error));
    }
    setLead(res.data);
    setError(null);
    setNotice(message ?? null);
  }

  async function logActivity(e: FormEvent) {
    e.preventDefault();
    const payload: Record<string, unknown> = { kind, body: body.trim() };
    if (plan === "clear") payload.next_follow_up_at = null;
    else if (plan === "custom") {
      if (!custom) return setError("Pick the follow-up date and time.");
      payload.next_follow_up_at = fromLocalInput(custom);
    } else if (plan !== "keep") payload.next_follow_up_at = plan;
    setBusy(true);
    const res = await apiPost<Lead>(`/leads/${lead.id}/activities`, payload);
    done(res);
    if (res.ok) {
      setBody("");
      setPlan("keep");
      setCustom("");
    }
  }

  async function stage(to: Stage, lostReason?: string) {
    setBusy(true);
    const res = await apiPost<Lead>(`/leads/${lead.id}/stage`, { stage: to, lost_reason: lostReason ?? null });
    done(res, to === "won" ? "Marked won. Convert it to create the customer and project." : undefined);
    if (res.ok) {
      setLosing(false);
      setReason("");
    }
  }

  async function patch(fields: Record<string, unknown>) {
    setBusy(true);
    done(await apiPatch<Lead>(`/leads/${lead.id}`, fields));
  }

  async function convert(opts: { customerId?: string; force?: boolean }) {
    setBusy(true);
    setDupCustomer(null);
    const res = await apiPost<Lead>(`/leads/${lead.id}/convert${opts.force ? "?force=true" : ""}`, {
      customer_id: opts.customerId ?? null,
      create_project: withProject,
    });
    if (!res.ok && res.error.code === "duplicate_customer" && res.error.details && typeof res.error.details === "object") {
      setBusy(false);
      const d = res.error.details as { existing_customer_id: string; existing_customer_name: string };
      return setDupCustomer({ id: d.existing_customer_id, name: d.existing_customer_name });
    }
    done(res, "Converted. The customer, site and project are ready.");
  }

  async function remove() {
    if (!window.confirm(`Delete ${lead.code} (${lead.name}) and its history? This cannot be undone.`)) return;
    setBusy(true);
    const res = await apiCall<void>("DELETE", `/leads/${lead.id}`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    router.push("/app/leads");
    router.refresh();
  }

  if (editing) {
    return (
      <div>
        <PageHeader title={`Edit ${lead.name}`} back={{ href: `/app/leads/${lead.id}`, label: lead.code }} />
        <LeadForm
          lead={lead}
          members={members}
          meId={meId}
          onCancel={() => setEditing(false)}
          onSaved={(l) => {
            setLead(l);
            setEditing(false);
            setNotice("Saved.");
          }}
        />
      </div>
    );
  }

  const wa = lead.phone ? phoneDigits(lead.phone) : null;

  return (
    <div className="space-y-6">
      <PageHeader
        back={{ href: "/app/leads", label: "Leads" }}
        title={
          <span className="flex flex-wrap items-center gap-2">
            {lead.name}
            <StageBadge stage={lead.stage} />
            <PriorityBadge priority={lead.priority} />
          </span>
        }
        description={[lead.code, lead.company, lead.city, SOURCE_LABEL[lead.source], `added ${day(lead.created_at)}`].filter(Boolean).join(" · ")}
        actions={
          <>
            {lead.phone && (
              <a href={`tel:+${wa}`} className="btn btn-secondary">
                <Icon name="phone" className="h-4 w-4" /> Call
              </a>
            )}
            {wa && (
              <a href={`https://wa.me/${wa}`} target="_blank" rel="noopener noreferrer" className="btn btn-secondary">
                <Icon name="mail" className="h-4 w-4" /> WhatsApp
              </a>
            )}
            {lead.email && (
              <a href={`mailto:${lead.email}`} className="btn btn-secondary">
                <Icon name="mail" className="h-4 w-4" /> Email
              </a>
            )}
            {canEdit && (
              <button type="button" className="btn btn-secondary" onClick={() => setEditing(true)}>
                <Icon name="edit" className="h-4 w-4" /> Edit
              </button>
            )}
            {canDelete && !lead.customer && (
              <button type="button" disabled={busy} className="btn btn-ghost text-red-700" onClick={remove}>
                <Icon name="trash" className="h-4 w-4" /> Delete
              </button>
            )}
          </>
        }
      />

      {error && <p role="alert" className="alert-error">{error}</p>}
      {notice && <p role="status" className="alert-success">{notice}</p>}

      {/* Pipeline */}
      <section className="card card-body space-y-3" aria-label="Stage">
        <ol className="flex flex-wrap gap-1.5">
          {OPEN_STAGES.map((s, i) => {
            const at = OPEN_STAGES.indexOf(lead.stage as Stage);
            const reached = lead.stage === "won" || (at >= 0 && i <= at);
            return (
              <li key={s}>
                <button
                  type="button"
                  disabled={!canEdit || busy || lead.stage === s || !!lead.customer}
                  onClick={() => stage(s)}
                  className={`rounded-full px-3 py-1.5 text-sm font-medium ring-1 ring-inset transition-colors disabled:cursor-default ${
                    lead.stage === s
                      ? "bg-brand text-white ring-brand"
                      : reached
                        ? "bg-brand-soft text-brand-dark ring-brand/30 hover:bg-brand/10"
                        : "bg-white text-slate-600 ring-slate-200 hover:bg-slate-50"
                  }`}
                >
                  {i + 1}. {STAGE_LABEL[s]}
                </button>
              </li>
            );
          })}
          {canEdit && !closed && (
            <>
              <li className="ml-auto">
                <button type="button" disabled={busy} className="btn btn-primary btn-sm" onClick={() => stage("won")}>
                  <Icon name="check" className="h-4 w-4" /> Won
                </button>
              </li>
              <li>
                <button type="button" disabled={busy} className="btn btn-secondary btn-sm" onClick={() => setLosing(true)}>
                  Lost…
                </button>
              </li>
            </>
          )}
        </ol>
        {lead.stage === "lost" && (
          <p className="text-sm text-slate-600">
            Lost {day(lead.closed_at)}: {lead.lost_reason}. Pick a stage above to reopen it.
          </p>
        )}
        {losing && (
          <form
            className="flex flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void stage("lost", reason.trim());
            }}
          >
            <input
              required
              maxLength={500}
              list="lost-reasons"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              className="input min-w-64 flex-1"
              placeholder="Why was it lost?"
              autoFocus
            />
            <datalist id="lost-reasons">
              {["Price too high", "Chose another installer", "No response", "Not enough roof space", "Postponed", "Loan or subsidy not approved", "Not interested"].map((r) => (
                <option key={r} value={r} />
              ))}
            </datalist>
            <button type="submit" disabled={busy} className="btn btn-danger btn-sm">Mark lost</button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLosing(false)}>Cancel</button>
          </form>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        {/* Activity */}
        <section className="space-y-4">
          {canEdit && (
            <form onSubmit={logActivity} className="card card-body space-y-3">
              <h2 className="section-title">Log what happened</h2>
              <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Kind">
                {LOGGABLE.map((k) => (
                  <button
                    key={k}
                    type="button"
                    role="radio"
                    aria-checked={kind === k}
                    onClick={() => setKind(k)}
                    className={`btn btn-sm ${kind === k ? "btn-primary" : "btn-secondary"}`}
                  >
                    {ACTIVITY_LABEL[k]}
                  </button>
                ))}
              </div>
              <textarea
                required
                rows={3}
                maxLength={4000}
                value={body}
                onChange={(e) => setBody(e.target.value)}
                className="input"
                placeholder={kind === "call" ? "What did they say? e.g. Interested, wants a site visit on Saturday" : "What happened?"}
              />
              <div className="flex flex-wrap items-end gap-2">
                <label className="field-label">
                  Next follow-up
                  <select value={plan} onChange={(e) => setPlan(e.target.value)} className="input" disabled={closed}>
                    <option value="keep">{lead.next_follow_up_at ? `Keep (${when(lead.next_follow_up_at)})` : "None planned"}</option>
                    {presets.map((p) => (
                      <option key={p.label} value={p.iso}>{p.label}</option>
                    ))}
                    <option value="custom">Pick a date and time…</option>
                    {lead.next_follow_up_at && <option value="clear">No follow-up</option>}
                  </select>
                </label>
                {plan === "custom" && (
                  <label className="field-label">
                    <span className="sr-only">Follow-up date and time</span>
                    <input type="datetime-local" value={custom} onChange={(e) => setCustom(e.target.value)} className="input" />
                  </label>
                )}
                <button type="submit" disabled={busy || !body.trim()} className="btn btn-primary ml-auto">
                  {busy ? "Saving…" : "Save"}
                </button>
              </div>
            </form>
          )}

          <div className="card">
            <h2 className="section-title border-b border-slate-100 px-6 py-4">History</h2>
            <ol className="divide-y divide-slate-100">
              {lead.activities.map((a) => {
                const { title, text } = describe(a);
                const human = a.kind in KIND_ICON;
                return (
                  <li key={a.id} className="flex gap-3 px-6 py-3 text-sm">
                    <span className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${human ? "bg-brand-soft text-brand" : "bg-slate-100 text-slate-500"}`}>
                      <Icon name={KIND_ICON[a.kind] ?? "activity"} className="h-3.5 w-3.5" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className={human ? "font-medium text-slate-900" : "text-slate-600"}>{title}</p>
                      {text && <p className="mt-0.5 whitespace-pre-line text-slate-700">{text}</p>}
                      <p className="mt-0.5 text-xs text-slate-400">
                        {when(a.created_at)}
                        {a.created_by ? ` · ${a.created_by.name}` : ""}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>
        </section>

        {/* Details */}
        <aside className="space-y-4">
          <section className="card card-body space-y-3 text-sm">
            <h2 className="section-title">Follow-up</h2>
            <p>
              {closed ? <span className="text-slate-400">Closed</span> : <FollowUp iso={lead.next_follow_up_at} due={dueState(lead.next_follow_up_at, now)} />}
            </p>
            {lead.last_contacted_at && <p className="text-slate-500">Last contact {when(lead.last_contacted_at)}</p>}
            <label className="field-label">
              Owner
              <select
                value={lead.assigned_to?.id ?? ""}
                disabled={!canEdit || busy}
                onChange={(e) => void patch({ assigned_to: e.target.value || null })}
                className="input"
              >
                <option value="">Nobody</option>
                {members.map((m) => (
                  <option key={m.user_id} value={m.user_id}>{m.user_id === meId ? `${m.full_name} (me)` : m.full_name}</option>
                ))}
                {lead.assigned_to && !members.some((m) => m.user_id === lead.assigned_to?.id) && (
                  <option value={lead.assigned_to.id}>{lead.assigned_to.name}</option>
                )}
              </select>
            </label>
          </section>

          <section className="card card-body text-sm">
            <h2 className="section-title mb-2">Details</h2>
            <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-1.5">
              {(
                [
                  ["Mobile", lead.phone],
                  ["Email", lead.email],
                  ["Address", [lead.address, lead.city, lead.region, lead.postal_code].filter(Boolean).join(", ") || null],
                  ["Type", CUSTOMER_TYPE_LABEL[lead.customer_type]],
                  ["System size", lead.capacity_kwp && `${fmtDecimal(lead.capacity_kwp)} kWp`],
                  ["System type", lead.system_type && SYSTEM_TYPE_LABEL[lead.system_type]],
                  ["Monthly bill", lead.monthly_bill && rupees(lead.monthly_bill)],
                  ["Monthly units", lead.monthly_consumption_kwh && `${fmtDecimal(lead.monthly_consumption_kwh)} kWh`],
                  ["Roof", lead.roof_type && ROOF_TYPE_LABEL[lead.roof_type]],
                  ["Deal value", lead.estimated_value && rupees(lead.estimated_value)],
                  ["Source", [SOURCE_LABEL[lead.source], lead.source_detail].filter(Boolean).join(": ")],
                ] as [string, string | null][]
              ).map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-slate-500">{k}</dt>
                  <dd className="min-w-0 break-words text-slate-800">{v || <span className="text-slate-400">—</span>}</dd>
                </div>
              ))}
            </dl>
            {lead.requirement && <p className="mt-3 whitespace-pre-line rounded-lg bg-slate-50 p-3 text-slate-700">{lead.requirement}</p>}
          </section>

          <section className="card card-body space-y-3 text-sm">
            <h2 className="section-title">Customer and project</h2>
            {lead.customer ? (
              <ul className="space-y-1.5">
                <li>
                  Customer: <Link href={`/app/customers/${lead.customer.id}`} className="link">{lead.customer.label}</Link>
                </li>
                {lead.site && (
                  <li>
                    Site: <Link href={`/app/sites/${lead.site.id}`} className="link">{lead.site.label}</Link>
                  </li>
                )}
                {lead.project && (
                  <li>
                    Project: <Link href={`/app/projects/${lead.project.id}`} className="link">{lead.project.label}</Link>
                  </li>
                )}
                <li className="text-xs text-slate-500">Converted {day(lead.converted_at)}</li>
              </ul>
            ) : lead.stage === "lost" ? (
              <p className="text-slate-500">Reopen the lead to convert it.</p>
            ) : canEdit ? (
              <>
                <p className="text-slate-600">
                  When they say yes, make the customer and a site at this address{withProject ? ", and start a draft project" : ""} in one step.
                </p>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={withProject} onChange={(e) => setWithProject(e.target.checked)} />
                  Start a draft project{lead.capacity_kwp ? ` (${fmtDecimal(lead.capacity_kwp)} kWp)` : ""}
                </label>
                {dupCustomer ? (
                  <div role="alert" className="space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-900">
                    <p>
                      <strong>{dupCustomer.name}</strong> is already a customer with this phone or email.
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <button type="button" disabled={busy} className="btn btn-primary btn-sm" onClick={() => convert({ customerId: dupCustomer.id })}>
                        Add to {dupCustomer.name}
                      </button>
                      <button type="button" disabled={busy} className="btn btn-ghost btn-sm" onClick={() => convert({ force: true })}>
                        Create a new customer
                      </button>
                    </div>
                  </div>
                ) : (
                  <button type="button" disabled={busy} className="btn btn-primary w-full" onClick={() => convert({})}>
                    <Icon name="building" className="h-4 w-4" /> Convert to customer
                  </button>
                )}
              </>
            ) : (
              <p className="text-slate-500">Not converted yet.</p>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}

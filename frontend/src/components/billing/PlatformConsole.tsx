"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import MarketAdminPanel from "@/components/market/MarketAdminPanel";
import SuppliersAdminPanel from "@/components/market/SuppliersAdminPanel";
import TsdAccessPanel from "@/components/tsd/TsdAccessPanel";
import ActivityPanel from "@/components/platform/ActivityPanel";
import PlatformBooksPanel from "@/components/platform/PlatformBooksPanel";
import PlatformOverview from "@/components/platform/PlatformOverview";
import ReasonForm from "@/components/platform/ReasonForm";
import UsersPanel from "@/components/platform/UsersPanel";
import Icon from "@/components/ui/Icon";
import {
  ACCOUNTING_TIER_LABEL,
  type OrgRow,
  type PaymentEvent,
  type Plan,
  type Reconciliation,
  SUB_STATUS,
  day,
  limitText,
  priceLabel,
} from "@/lib/billing";
import { type ApiError, apiCall, apiGet, apiPatch, apiPost, describeError } from "@/lib/client";
import type { MarketSettings, MarketSummary, PlatformOrder, PlatformSupplier } from "@/lib/market";
import type { PlatformTsd } from "@/lib/tsd";
import { type ActivityPage, type Overview, type PlatformBooks, type PlatformUser, STATUS_BADGE } from "@/lib/platform";

type Props = {
  plans: Plan[];
  orgs: OrgRow[];
  events: PaymentEvent[];
  tsd: PlatformTsd | null;
  overview: Overview | null;
  users: PlatformUser[];
  activity: ActivityPage | null;
  suppliers: PlatformSupplier[];
  market: { summary: MarketSummary | null; settings: MarketSettings | null; orders: PlatformOrder[] };
  books: PlatformBooks | null;
};
type Tab = "overview" | "companies" | "users" | "suppliers" | "market" | "plans" | "tsd" | "payments" | "books" | "activity";

const PLAN_STATUS: Record<Plan["status"], string> = {
  draft: "bg-slate-100 text-slate-700 ring-slate-200",
  active: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  retired: "bg-slate-100 text-slate-500 ring-slate-200",
};

const OUTCOME: Record<string, string> = {
  processed: "text-emerald-700",
  ignored: "text-amber-700",
  failed: "text-red-700",
};

const num = (v: string) => (v.trim() === "" ? null : Number(v));

function NewPlanForm({ onDone, busy, setBusy }: { onDone: (e: ApiError | null) => void; busy: boolean; setBusy: (b: boolean) => void }) {
  const [f, setF] = useState({
    code: "",
    name: "",
    description: "",
    currency_code: "INR",
    price_amount: "",
    billing_interval: "month",
    trial_days: "0",
    max_members: "",
    max_active_projects: "",
    max_documents_per_month: "",
    accounting_tier: "basic",
    sort_order: "0",
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setF({ ...f, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const res = await apiPost<Plan>("/platform/plans", {
      code: f.code.trim(),
      name: f.name.trim(),
      description: f.description.trim() || null,
      currency_code: f.currency_code.trim().toUpperCase(),
      price_amount: f.price_amount.trim(),
      billing_interval: f.billing_interval,
      trial_days: Number(f.trial_days || 0),
      max_members: num(f.max_members),
      max_active_projects: num(f.max_active_projects),
      max_documents_per_month: num(f.max_documents_per_month),
      accounting_tier: f.accounting_tier,
      sort_order: Number(f.sort_order || 0),
    });
    setBusy(false);
    onDone(res.ok ? null : res.error);
  }

  return (
    <form onSubmit={submit} className="card card-body space-y-4">
      <h3 className="font-semibold text-slate-900">New plan</h3>
      <p className="text-sm text-slate-600">
        New plans start as drafts. Price and limits can be changed while a plan is a draft and are fixed once it is active,
        so existing customers keep what they paid for. Leave a limit empty for unlimited.
      </p>
      <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <label className="field-label">
          Code
          <input required value={f.code} onChange={set("code")} pattern="[a-z0-9][a-z0-9\-]{1,39}" placeholder="pro-monthly" className="input font-mono" />
        </label>
        <label className="field-label">
          Name
          <input required value={f.name} onChange={set("name")} maxLength={80} placeholder="Pro" className="input" />
        </label>
        <label className="field-label">
          Price
          <input required value={f.price_amount} onChange={set("price_amount")} inputMode="decimal" placeholder="2499" className="input" />
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="field-label">
            Currency
            <input required value={f.currency_code} onChange={set("currency_code")} maxLength={3} className="input uppercase" />
          </label>
          <label className="field-label">
            Every
            <select value={f.billing_interval} onChange={set("billing_interval")} className="input">
              <option value="month">month</option>
              <option value="year">year</option>
            </select>
          </label>
        </div>
        <label className="field-label">
          Team members
          <input type="number" min={1} value={f.max_members} onChange={set("max_members")} placeholder="Unlimited" className="input" />
        </label>
        <label className="field-label">
          Active projects
          <input type="number" min={1} value={f.max_active_projects} onChange={set("max_active_projects")} placeholder="Unlimited" className="input" />
        </label>
        <label className="field-label">
          Documents a month
          <input type="number" min={1} value={f.max_documents_per_month} onChange={set("max_documents_per_month")} placeholder="Unlimited" className="input" />
        </label>
        <label className="field-label">
          Accounting
          <select value={f.accounting_tier} onChange={set("accounting_tier")} className="input">
            <option value="none">{ACCOUNTING_TIER_LABEL.none}</option>
            <option value="basic">{ACCOUNTING_TIER_LABEL.basic}</option>
            <option value="advanced">{ACCOUNTING_TIER_LABEL.advanced}</option>
          </select>
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="field-label">
            Trial days
            <input type="number" min={0} max={90} value={f.trial_days} onChange={set("trial_days")} className="input" />
          </label>
          <label className="field-label">
            Order
            <input type="number" min={0} max={1000} value={f.sort_order} onChange={set("sort_order")} className="input" />
          </label>
        </div>
        <label className="field-label sm:col-span-2 lg:col-span-4">
          Description
          <input value={f.description} onChange={set("description")} maxLength={500} className="input" />
        </label>
      </fieldset>
      <button type="submit" className="btn btn-primary" disabled={busy}>
        <Icon name="plus" className="h-4 w-4" />
        Create draft plan
      </button>
    </form>
  );
}

function GrantForm({ org, plans, onDone }: { org: OrgRow; plans: Plan[]; onDone: (msg: string | null, e: ApiError | null) => void }) {
  const active = plans.filter((p) => p.status === "active");
  const [plan, setPlan] = useState(active[0]?.code ?? "");
  const [days, setDays] = useState("30");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const res = await apiPost(`/platform/organizations/${org.id}/subscription`, { plan_code: plan, days: Number(days), note: note.trim() });
    setBusy(false);
    onDone(res.ok ? `${org.name} now has the ${plan} plan for ${days} days.` : null, res.ok ? null : res.error);
  }
  return (
    <form onSubmit={submit} className="mt-3 grid gap-3 rounded-lg bg-slate-50 p-3 sm:grid-cols-[1fr_6rem_2fr_auto] sm:items-end">
      <label className="field-label">
        Plan
        <select value={plan} onChange={(e) => setPlan(e.target.value)} className="input">
          {active.map((p) => (
            <option key={p.id} value={p.code}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      <label className="field-label">
        Days
        <input type="number" min={1} max={3660} required value={days} onChange={(e) => setDays(e.target.value)} className="input" />
      </label>
      <label className="field-label">
        Reason (kept in the activity log)
        <input required minLength={3} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Pilot customer" className="input" />
      </label>
      <button type="submit" className="btn btn-primary" disabled={busy || !plan}>
        Give plan
      </button>
    </form>
  );
}

export default function PlatformConsole({ plans, orgs: initialOrgs, events, tsd, overview, users, activity, suppliers, market, books }: Props) {
  const router = useRouter();
  const [tab, setTab] = useState<Tab>("overview");
  const [statusFor, setStatusFor] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [orgs, setOrgs] = useState(initialOrgs);
  const [granting, setGranting] = useState<string | null>(null);
  const [recon, setRecon] = useState<Reconciliation | null>(null);

  const report = (msg: string | null, e: ApiError | null) => {
    setError(e ? describeError(e) : null);
    setNotice(e ? null : msg);
    if (!e) router.refresh();
  };

  async function patch(p: Plan, body: Record<string, unknown>, msg: string) {
    setBusy(true);
    const res = await apiPatch<Plan>(`/platform/plans/${p.id}`, body);
    setBusy(false);
    report(msg, res.ok ? null : res.error);
  }

  async function search(e: React.FormEvent) {
    e.preventDefault();
    const res = await apiGet<OrgRow[]>(`/platform/organizations${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`);
    if (res.ok) setOrgs(res.data);
    else setError(describeError(res.error));
  }

  async function setOrgStatus(o: OrgRow, status: "active" | "suspended", reason: string) {
    const res = await apiPatch<{ status: string }>(`/platform/organizations/${o.id}/status`, { status, reason });
    if (!res.ok) return report(null, res.error);
    setOrgs((all) => all.map((x) => (x.id === o.id ? { ...x, status: res.data.status } : x)));
    setStatusFor(null);
    report(
      status === "suspended"
        ? `${o.name} is suspended. Its team cannot open the company until you reactivate it.`
        : `${o.name} is active again.`,
      null,
    );
  }

  async function reconcile() {
    setBusy(true);
    const res = await apiCall<Reconciliation>("GET", "/platform/billing/reconcile?days=35");
    setBusy(false);
    if (res.ok) setRecon(res.data);
    else setError(describeError(res.error));
  }

  const tabs: [Tab, string][] = [
    ["overview", "Overview"],
    ["companies", "Companies"],
    ["users", "Users"],
    ["suppliers", "Suppliers"],
    ["market", "Marketplace"],
    ["plans", "Plans"],
    ["tsd", "TSD stock"],
    ["payments", "Payment messages"],
    ["books", "Platform books"],
    ["activity", "Activity"],
  ];

  const open = (t: Tab) => {
    setTab(t);
    setError(null);
    setNotice(null);
  };

  return (
    <div className="space-y-5">
      <div role="tablist" aria-label="Platform sections" className="flex gap-1 overflow-x-auto border-b border-slate-200">
        {tabs.map(([k, label]) => (
          <button
            key={k}
            type="button"
            role="tab"
            aria-selected={tab === k}
            onClick={() => open(k)}
            className={`-mb-px whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium ${
              tab === k ? "border-brand text-brand-dark" : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {error && <p role="alert" className="alert-error">{error}</p>}
      {notice && <p role="status" className="alert-success">{notice}</p>}

      {tab === "overview" && <PlatformOverview o={overview} onOpen={open} />}
      {tab === "users" && <UsersPanel initial={users} report={report} />}
      {tab === "books" && <PlatformBooksPanel initial={books} report={report} />}
      {tab === "activity" && <ActivityPanel initial={activity} report={report} />}
      {tab === "suppliers" && <SuppliersAdminPanel initial={suppliers} report={report} />}
      {tab === "market" && <MarketAdminPanel summary={market.summary} settings={market.settings} orders={market.orders} report={report} />}

      {tab === "plans" && (
        <>
          <div className="card overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Plan</th>
                  <th>Price</th>
                  <th>Members</th>
                  <th>Projects</th>
                  <th>Docs / month</th>
                  <th>Accounting</th>
                  <th>Status</th>
                  <th className="text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {plans.length === 0 && (
                  <tr>
                    <td colSpan={8} className="text-slate-500">
                      No plans yet. Until a default plan is active, companies have no limits.
                    </td>
                  </tr>
                )}
                {plans.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <span className="font-medium text-slate-900">{p.name}</span>
                      {p.is_default && <span className="ml-2 rounded-full bg-brand-soft px-2 py-0.5 text-xs font-semibold text-brand-dark">Default</span>}
                      <span className="block font-mono text-xs text-slate-500">{p.code}</span>
                    </td>
                    <td className="whitespace-nowrap tabular-nums">
                      {priceLabel(p)}
                      {p.trial_days > 0 && <span className="block text-xs text-slate-500">{p.trial_days}-day trial</span>}
                    </td>
                    <td className="tabular-nums">{limitText(p.max_members)}</td>
                    <td className="tabular-nums">{limitText(p.max_active_projects)}</td>
                    <td className="tabular-nums">{limitText(p.max_documents_per_month)}</td>
                    <td>
                      {p.status === "retired" ? (
                        ACCOUNTING_TIER_LABEL[p.accounting_tier]
                      ) : (
                        <select
                          aria-label={`Accounting on ${p.name}`}
                          value={p.accounting_tier}
                          disabled={busy}
                          onChange={(e) =>
                            patch(
                              p,
                              { accounting_tier: e.target.value },
                              `Companies on ${p.name} now get ${ACCOUNTING_TIER_LABEL[e.target.value as Plan["accounting_tier"]].toLowerCase()}.`,
                            )
                          }
                          className="input mt-0 py-1 text-sm"
                        >
                          <option value="none">{ACCOUNTING_TIER_LABEL.none}</option>
                          <option value="basic">{ACCOUNTING_TIER_LABEL.basic}</option>
                          <option value="advanced">{ACCOUNTING_TIER_LABEL.advanced}</option>
                        </select>
                      )}
                    </td>
                    <td>
                      <span className={`rounded-full px-2 py-0.5 text-xs font-semibold capitalize ring-1 ring-inset ${PLAN_STATUS[p.status]}`}>{p.status}</span>
                    </td>
                    <td>
                      <div className="flex flex-wrap justify-end gap-1.5">
                        {p.status === "draft" && (
                          <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => patch(p, { status: "active" }, `${p.name} is now active. Its price and limits are fixed.`)}>
                            Activate
                          </button>
                        )}
                        {p.status === "active" && !p.is_default && (
                          <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => patch(p, { is_default: true }, `${p.name} is now the default plan.`)}>
                            Make default
                          </button>
                        )}
                        {p.status === "active" && !p.is_default && (
                          <button type="button" className="btn btn-danger btn-sm" disabled={busy} onClick={() => patch(p, { status: "retired" }, `${p.name} is retired. Companies already on it keep it until it ends.`)}>
                            Retire
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <NewPlanForm busy={busy} setBusy={setBusy} onDone={(e) => report("Draft plan created.", e)} />
        </>
      )}

      {tab === "companies" && (
        <>
          <form onSubmit={search} className="flex max-w-md gap-2">
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search companies" aria-label="Search companies" className="input mt-0" />
            <button type="submit" className="btn btn-secondary">
              <Icon name="search" className="h-4 w-4" />
              Search
            </button>
          </form>
          <div className="space-y-3">
            {orgs.length === 0 && <p className="text-sm text-slate-500">No companies found.</p>}
            {orgs.map((o) => {
              const st = o.subscription ? SUB_STATUS[o.subscription.status] : null;
              return (
                <div key={o.id} className="card card-body">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="font-semibold text-slate-900">
                        {o.name}
                        {o.status !== "active" && (
                          <span className={`ml-2 rounded-full px-2 py-0.5 text-xs font-semibold capitalize ring-1 ring-inset ${STATUS_BADGE[o.status] ?? ""}`}>
                            {o.status}
                          </span>
                        )}
                      </p>
                      <p className="text-xs text-slate-500">Joined {day(o.created_at)}</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-medium text-slate-700">{o.plan_code ?? (o.source === "unlimited" ? "No limits" : "—")}</span>
                      {st && <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${st.cls}`}>{st.label}</span>}
                      {o.subscription && <span className="text-xs text-slate-500">until {day(o.subscription.current_period_end)}</span>}
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => setGranting(granting === o.id ? null : o.id)}>
                        Give plan
                      </button>
                      {o.status === "active" && (
                        <button type="button" className="btn btn-danger btn-sm" onClick={() => setStatusFor(statusFor === o.id ? null : o.id)}>
                          Suspend
                        </button>
                      )}
                      {o.status === "suspended" && (
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => setStatusFor(statusFor === o.id ? null : o.id)}>
                          Reactivate
                        </button>
                      )}
                    </div>
                  </div>
                  {statusFor === o.id && (
                    <ReasonForm
                      label={o.status === "active" ? "Why suspend this company? (kept in the activity log; their plan is not cancelled)" : "Why reactivate it?"}
                      button={o.status === "active" ? "Suspend company" : "Reactivate company"}
                      danger={o.status === "active"}
                      placeholder={o.status === "active" ? "Terms violation" : "Resolved"}
                      onSubmit={(reason) => setOrgStatus(o, o.status === "active" ? "suspended" : "active", reason)}
                      onCancel={() => setStatusFor(null)}
                    />
                  )}
                  <p className="mt-2 text-sm text-slate-600">
                    {o.usage.members} members · {o.usage.active_projects} active projects · {o.usage.documents_per_month} documents this month
                  </p>
                  {granting === o.id && (
                    <GrantForm
                      org={o}
                      plans={plans}
                      onDone={(msg, e) => {
                        report(msg, e);
                        if (!e) setGranting(null);
                      }}
                    />
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}

      {tab === "tsd" && <TsdAccessPanel initial={tsd} />}

      {tab === "payments" && (
        <>
          <div className="card card-body flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0 text-sm text-slate-600">
              <p className="font-medium text-slate-900">Reconciliation</p>
              <p>Compares the last 35 days of payments with the payment provider&apos;s own records.</p>
            </div>
            <button type="button" className="btn btn-secondary" disabled={busy} onClick={reconcile}>
              Check now
            </button>
            {recon && (
              <div className={`w-full rounded-lg p-3 text-sm ${recon.ok ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-800"}`}>
                {recon.ok ? (
                  <p>All {recon.checked} payments match ({recon.provider} provider).</p>
                ) : (
                  <ul className="list-disc space-y-1 pl-5">
                    {recon.missing_locally.length > 0 && <li>Missing here: {recon.missing_locally.join(", ")}</li>}
                    {recon.missing_at_provider.length > 0 && <li>Missing at provider: {recon.missing_at_provider.join(", ")}</li>}
                    {recon.mismatched.map((m, i) => (
                      <li key={i}>
                        Different: {Object.entries(m).map(([k, v]) => `${k} ${v}`).join(", ")}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
          <div className="card overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Received</th>
                  <th>Type</th>
                  <th>Outcome</th>
                  <th>Event</th>
                </tr>
              </thead>
              <tbody>
                {events.length === 0 && (
                  <tr>
                    <td colSpan={4} className="text-slate-500">
                      No payment messages received yet.
                    </td>
                  </tr>
                )}
                {events.map((e) => (
                  <tr key={e.id}>
                    <td className="whitespace-nowrap">{new Date(e.received_at).toLocaleString("en-IN")}</td>
                    <td className="font-mono text-xs">{e.event_type}</td>
                    <td className={`capitalize ${OUTCOME[e.outcome ?? ""] ?? "text-slate-500"}`}>
                      {e.outcome ?? "pending"}
                      {e.error && <span className="block text-xs normal-case text-slate-500">{e.error.replaceAll("_", " ")}</span>}
                    </td>
                    <td className="font-mono text-xs text-slate-500">
                      {e.provider}/{e.provider_event_id}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

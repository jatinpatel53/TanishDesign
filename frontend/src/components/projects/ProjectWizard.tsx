"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import CustomerTypeBadge from "@/components/crm/CustomerTypeBadge";
import Icon from "@/components/ui/Icon";
import { apiGet, apiPost, describeError } from "@/lib/client";
import { type CustomerPage, type CustomerSummary, fmtDecimal, ROOF_TYPE_LABEL, type Site, type SitePage } from "@/lib/crm";
import { type Project, SYSTEM_TYPE_HINT, SYSTEM_TYPE_LABEL, type SystemType } from "@/lib/projects";

type Props = { customer: CustomerSummary | null; site: Site | null };
type StepKey = "customer" | "site" | "system" | "review";
const STEPS: { key: StepKey; label: string }[] = [
  { key: "customer", label: "Customer" },
  { key: "site", label: "Site" },
  { key: "system", label: "System" },
  { key: "review", label: "Review" },
];

// Same rules of thumb as the site page: about 10 m² of roof and 120 kWh a month per kWp.
function suggest(value: string | null, divisor: number): string | null {
  if (!value) return null;
  const n = Number(value) / divisor;
  return Number.isFinite(n) && n > 0 ? (Math.round(n * 10) / 10).toFixed(1).replace(/\.0$/, "") : null;
}

function Stepper({ at, reach, go }: { at: number; reach: number; go: (i: number) => void }) {
  return (
    <ol className="mb-6 flex flex-wrap items-center gap-2 text-sm" aria-label="Progress">
      {STEPS.map((s, i) => {
        const done = i < at;
        const here = i === at;
        return (
          <li key={s.key} className="flex items-center gap-2">
            <button
              type="button"
              disabled={i > reach}
              onClick={() => go(i)}
              aria-current={here ? "step" : undefined}
              className={`flex items-center gap-2 rounded-full px-3 py-1.5 font-medium transition-colors ${
                here ? "bg-brand text-white" : done ? "bg-brand-soft text-brand-dark hover:bg-brand-soft/70" : "bg-slate-100 text-slate-500"
              } disabled:cursor-not-allowed`}
            >
              <span className={`flex h-5 w-5 items-center justify-center rounded-full text-xs ${here ? "bg-white/20" : done ? "bg-white" : "bg-white"}`}>
                {done ? <Icon name="check" className="h-3.5 w-3.5" /> : i + 1}
              </span>
              {s.label}
            </button>
            {i < STEPS.length - 1 && <span className="h-px w-6 bg-slate-300" aria-hidden />}
          </li>
        );
      })}
    </ol>
  );
}

function Choice({ selected, onClick, children }: { selected: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={selected}
      className={`w-full rounded-xl border p-4 text-left transition-all ${
        selected ? "border-brand bg-brand-soft/50 ring-2 ring-brand/30" : "border-slate-200 bg-white hover:border-brand/50 hover:shadow-sm"
      }`}
    >
      {children}
    </button>
  );
}

export default function ProjectWizard({ customer: c0, site: s0 }: Props) {
  const router = useRouter();
  const [at, setAt] = useState(s0 ? 2 : c0 ? 1 : 0);
  const [customer, setCustomer] = useState<CustomerSummary | null>(c0);
  const [site, setSite] = useState<Site | null>(s0);
  const [q, setQ] = useState("");
  const [customers, setCustomers] = useState<CustomerSummary[] | null>(null);
  const [sites, setSites] = useState<Site[] | null>(null);
  const [systemType, setSystemType] = useState<SystemType>("grid_tied");
  const [capacity, setCapacity] = useState("");
  const [tariff, setTariff] = useState("8");
  const [capex, setCapex] = useState("");
  const [name, setName] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reach = site ? 3 : customer ? 1 : 0;

  useEffect(() => {
    if (at !== 0) return;
    const t = setTimeout(async () => {
      const params = new URLSearchParams({ limit: "12" });
      if (q.trim()) params.set("q", q.trim());
      const res = await apiGet<CustomerPage>(`/customers?${params}`);
      setCustomers(res.ok ? res.data.items : []);
    }, 200);
    return () => clearTimeout(t);
  }, [q, at]);

  useEffect(() => {
    if (at !== 1 || !customer) return;
    let live = true;
    apiGet<SitePage>(`/sites?customer_id=${customer.id}&limit=100`).then((res) => {
      if (live) setSites(res.ok ? res.data.items : []);
    });
    return () => {
      live = false;
    };
  }, [at, customer]);

  const byRoof = suggest(site?.roof_area_m2 ?? null, 10);
  const byUse = suggest(site?.monthly_consumption_kwh ?? null, 120);
  const autoName = site ? (capacity ? `${site.name} ${capacity} kWp` : site.name) : "";
  const capacityBad = capacity !== "" && !(Number(capacity) > 0);

  async function create() {
    if (!site) return;
    setBusy(true);
    setError(null);
    const res = await apiPost<Project>("/projects", {
      site_id: site.id,
      system_type: systemType,
      name: name.trim() || null,
      notes: notes.trim() || null,
      assumptions: { capacity_kwp: capacity || null, tariff_per_kwh: tariff || null, capex_per_kwp: capex || null },
    });
    if (!res.ok) {
      setBusy(false);
      return setError(describeError(res.error));
    }
    router.push(`/app/projects/${res.data.id}`);
  }

  return (
    <div className="max-w-4xl">
      <Stepper at={at} reach={reach} go={setAt} />

      {at === 0 && (
        <section className="card card-body">
          <h2 className="section-title">Who is this project for?</h2>
          <p className="hint">Search your customers, or add a new one first.</p>
          <div className="mt-4 flex flex-wrap gap-3">
            <span className="relative min-w-[16rem] flex-1">
              <Icon name="search" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                autoFocus
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Name, phone, email or city"
                aria-label="Search customers"
                className="input pl-9"
              />
            </span>
            <Link href="/app/customers/new" className="btn btn-secondary">
              <Icon name="plus" className="h-4 w-4" />
              New customer
            </Link>
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {customers === null && <p className="text-sm text-slate-500">Loading…</p>}
            {customers?.length === 0 && <p className="text-sm text-slate-500">No customers match. Try another search or add a new customer.</p>}
            {customers?.map((x) => (
              <Choice
                key={x.id}
                selected={customer?.id === x.id}
                onClick={() => {
                  if (customer?.id !== x.id) {
                    setSite(null);
                    setSites(null);
                  }
                  setCustomer(x);
                  setAt(1);
                }}
              >
                <span className="flex items-start justify-between gap-2">
                  <span className="font-medium text-slate-900">{x.name}</span>
                  <CustomerTypeBadge type={x.customer_type} />
                </span>
                <span className="mt-1 block text-sm text-slate-500">
                  {[x.primary_contact, [x.city, x.region].filter(Boolean).join(", ")].filter(Boolean).join(" · ") || "No contact or city yet"}
                </span>
              </Choice>
            ))}
          </div>
        </section>
      )}

      {at === 1 && customer && (
        <section className="card card-body">
          <h2 className="section-title">Which site of {customer.name}?</h2>
          <p className="hint">A project is designed for one rooftop or ground site.</p>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {sites === null && <p className="text-sm text-slate-500">Loading…</p>}
            {sites?.map((x) => (
              <Choice
                key={x.id}
                selected={site?.id === x.id}
                onClick={() => {
                  setSite(x);
                  setAt(2);
                }}
              >
                <span className="font-medium text-slate-900">{x.name}</span>
                <span className="mt-1 block text-sm text-slate-500">{[x.city, x.region].filter(Boolean).join(", ") || "Address not added"}</span>
                <span className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600">
                  {x.roof_type && <span>{ROOF_TYPE_LABEL[x.roof_type]}</span>}
                  {x.roof_area_m2 && <span>{fmtDecimal(x.roof_area_m2, "m²")}</span>}
                  {x.monthly_consumption_kwh && <span>{fmtDecimal(x.monthly_consumption_kwh, "kWh a month")}</span>}
                </span>
              </Choice>
            ))}
            <Link
              href={`/app/customers/${customer.id}/sites/new`}
              className="flex min-h-24 items-center justify-center gap-2 rounded-xl border border-dashed border-slate-300 p-4 text-sm font-medium text-slate-600 hover:border-brand hover:text-brand"
            >
              <Icon name="plus" className="h-4 w-4" />
              Add a new site
            </Link>
          </div>
          {sites?.length === 0 && <p className="mt-3 text-sm text-slate-500">This customer has no active sites yet. Add the site from the survey first.</p>}
        </section>
      )}

      {at === 2 && site && (
        <section className="card card-body space-y-6">
          <div>
            <h2 className="section-title">What kind of system?</h2>
            <div className="mt-3 grid gap-3 sm:grid-cols-3">
              {(Object.keys(SYSTEM_TYPE_LABEL) as SystemType[]).map((t) => (
                <Choice key={t} selected={systemType === t} onClick={() => setSystemType(t)}>
                  <span className="font-medium text-slate-900">{SYSTEM_TYPE_LABEL[t]}</span>
                  <span className="mt-1 block text-xs text-slate-500">{SYSTEM_TYPE_HINT[t]}</span>
                </Choice>
              ))}
            </div>
          </div>
          <div>
            <label className="field-label max-w-xs">
              System capacity (kWp)
              <input
                inputMode="decimal"
                value={capacity}
                onChange={(e) => setCapacity(e.target.value.trim())}
                placeholder="For example 5"
                aria-invalid={capacityBad}
                className="input"
              />
            </label>
            {capacityBad && <p className="mt-1 text-sm text-red-700">Enter a number above zero.</p>}
            {(byRoof || byUse) && (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                <span className="text-slate-500">Suggestions:</span>
                {byUse && (
                  <button type="button" onClick={() => setCapacity(byUse)} className="rounded-full bg-sun-soft px-3 py-1 font-medium text-amber-800 hover:bg-amber-100">
                    {byUse} kWp covers the monthly use
                  </button>
                )}
                {byRoof && (
                  <button type="button" onClick={() => setCapacity(byRoof)} className="rounded-full bg-brand-soft px-3 py-1 font-medium text-brand-dark hover:bg-brand-soft/70">
                    {byRoof} kWp fits the roof
                  </button>
                )}
              </div>
            )}
            <p className="hint mt-1">You can leave it empty and size it later in the project.</p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="field-label">
              Electricity tariff (₹ per unit)
              <input inputMode="decimal" value={tariff} onChange={(e) => setTariff(e.target.value.trim())} className="input" />
            </label>
            <label className="field-label">
              Installed cost (₹ per kWp, optional)
              <input inputMode="decimal" value={capex} onChange={(e) => setCapex(e.target.value.trim())} placeholder="For example 55000" className="input" />
            </label>
          </div>
          <div className="flex justify-between">
            <button type="button" onClick={() => setAt(1)} className="btn btn-ghost">Back</button>
            <button type="button" disabled={capacityBad} onClick={() => setAt(3)} className="btn btn-primary">
              Continue
              <Icon name="arrow" className="h-4 w-4" />
            </button>
          </div>
        </section>
      )}

      {at === 3 && site && customer && (
        <section className="card card-body space-y-5">
          <h2 className="section-title">Review and create</h2>
          <dl className="grid gap-4 rounded-xl bg-slate-50 p-4 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-xs uppercase tracking-wide text-slate-500">Customer</dt>
              <dd className="font-medium text-slate-900">{customer.name}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase tracking-wide text-slate-500">Site</dt>
              <dd className="font-medium text-slate-900">{site.name}{site.city && `, ${site.city}`}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase tracking-wide text-slate-500">System</dt>
              <dd className="font-medium text-slate-900">{SYSTEM_TYPE_LABEL[systemType]}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase tracking-wide text-slate-500">Capacity</dt>
              <dd className="font-medium text-slate-900">{capacity ? `${capacity} kWp` : "Set later"}</dd>
            </div>
          </dl>
          <label className="field-label">
            Project name
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder={autoName} maxLength={200} className="input" />
            <span className="hint">Leave empty to use “{autoName}”.</span>
          </label>
          <label className="field-label">
            Notes (optional)
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} maxLength={4000} className="input" placeholder="What the customer asked for, timelines, subsidy scheme…" />
          </label>
          {error && <p role="alert" className="alert-error">{error}</p>}
          <div className="flex justify-between">
            <button type="button" onClick={() => setAt(2)} className="btn btn-ghost">Back</button>
            <button type="button" disabled={busy} onClick={create} className="btn btn-primary">
              {busy ? "Creating…" : "Create project"}
            </button>
          </div>
        </section>
      )}
    </div>
  );
}

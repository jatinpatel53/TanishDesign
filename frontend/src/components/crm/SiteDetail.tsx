"use client";

import { useState } from "react";

import SiteForm from "@/components/crm/SiteForm";
import ProjectsPanel from "@/components/projects/ProjectsPanel";
import Icon, { type IconName } from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { apiCall, describeError } from "@/lib/client";
import type { ProjectSummary } from "@/lib/projects";
import { CONNECTION_LABEL, fmtDecimal, mapsUrl, PHASE_LABEL, ROOF_TYPE_LABEL, type Site } from "@/lib/crm";

const none = <span className="text-slate-400">Not added</span>;

function Fact({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="py-2">
      <dt className="text-xs uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-0.5 break-words text-sm text-slate-900">{value ?? none}</dd>
    </div>
  );
}

function Card({ icon, title, children }: { icon: IconName; title: string; children: React.ReactNode }) {
  return (
    <section className="card card-body">
      <div className="flex items-center gap-2">
        <Icon name={icon} className="h-5 w-5 text-brand" />
        <h2 className="section-title">{title}</h2>
      </div>
      <dl className="mt-2 grid gap-x-6 sm:grid-cols-2">{children}</dl>
    </section>
  );
}

// Rough guide only: about 10 m² of shadow-free roof per kWp, and about 120 kWh per kWp a month
// in most of India. The engineering checks in a later phase replace these with real numbers.
const M2_PER_KWP = 10;
const KWH_PER_KWP_MONTH = 120;

function roughKwp(value: string | null, divisor: number): string | null {
  if (value === null) return null;
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return null;
  return (Math.round((n / divisor) * 10) / 10).toFixed(1);
}

export default function SiteDetail({ initial, canEdit, projects }: { initial: Site; canEdit: boolean; projects: ProjectSummary[] | null }) {
  const [s, setS] = useState(initial);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const archived = s.status === "archived";

  async function setStatus(status: "active" | "archived") {
    if (status === "archived" && !window.confirm(`Archive ${s.name}? Nothing is deleted.`)) return;
    setBusy(true);
    setError(null);
    const res = await apiCall<Site>("PATCH", `/sites/${s.id}`, { status });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setS(res.data);
  }

  const address = [s.address_line1, s.address_line2, [s.city, s.region].filter(Boolean).join(", "), s.postal_code]
    .filter(Boolean)
    .join("\n");
  const byRoof = roughKwp(s.roof_area_m2, M2_PER_KWP);
  const byUse = roughKwp(s.monthly_consumption_kwh, KWH_PER_KWP_MONTH);

  return (
    <div>
      <PageHeader
        back={{ href: `/app/customers/${s.customer_id}`, label: s.customer_name }}
        title={s.name}
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            {archived && <span className="rounded-full bg-slate-200 px-2 py-0.5 text-xs font-medium text-slate-700">Archived</span>}
            <span>{[s.city, s.region].filter(Boolean).join(", ") || "Address not added"}</span>
          </span>
        }
        actions={
          canEdit && !editing ? (
            <>
              <button type="button" onClick={() => setEditing(true)} className="btn btn-secondary">
                <Icon name="edit" className="h-4 w-4" />
                Edit site
              </button>
              <button type="button" disabled={busy} onClick={() => setStatus(archived ? "active" : "archived")} className="btn btn-ghost">
                <Icon name="archive" className="h-4 w-4" />
                {archived ? "Restore" : "Archive"}
              </button>
            </>
          ) : undefined
        }
      />
      {error && <p role="alert" className="alert-error mb-4">{error}</p>}

      {editing ? (
        <div className="max-w-4xl">
          <SiteForm
            customerId={s.customer_id}
            customerName={s.customer_name}
            site={s}
            onSaved={(n) => {
              setS(n);
              setEditing(false);
            }}
            onCancel={() => setEditing(false)}
          />
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-6 lg:col-span-2">
            <Card icon="map" title="Location">
              <Fact label="Address" value={address ? <span className="whitespace-pre-line">{address}</span> : null} />
              <Fact
                label="Coordinates"
                value={
                  s.latitude && s.longitude ? (
                    <span>
                      <span className="font-mono">{s.latitude}, {s.longitude}</span>
                      <a href={mapsUrl(s.latitude, s.longitude)} target="_blank" rel="noopener noreferrer" className="link ml-2 whitespace-nowrap">
                        Open map
                      </a>
                    </span>
                  ) : null
                }
              />
            </Card>
            <Card icon="sun" title="Roof">
              <Fact label="Type" value={s.roof_type ? ROOF_TYPE_LABEL[s.roof_type] : null} />
              <Fact label="Usable area" value={fmtDecimal(s.roof_area_m2, "m²")} />
              <Fact label="Building height" value={fmtDecimal(s.building_height_m, "m")} />
            </Card>
            <Card icon="bolt" title="Electricity connection">
              <Fact label="Electricity company" value={s.utility_name} />
              <Fact label="Consumer number" value={s.consumer_number ? <span className="font-mono">{s.consumer_number}</span> : null} />
              <Fact label="Connection" value={s.grid_connection_type ? CONNECTION_LABEL[s.grid_connection_type] : null} />
              <Fact label="Supply" value={s.supply_phase ? PHASE_LABEL[s.supply_phase] : null} />
              <Fact label="Sanctioned load" value={fmtDecimal(s.sanctioned_load_kw, "kW")} />
              <Fact label="Tariff category" value={s.tariff_category} />
              <Fact label="Average monthly use" value={fmtDecimal(s.monthly_consumption_kwh, "kWh")} />
            </Card>
            {s.notes && (
              <section className="card card-body">
                <h2 className="section-title">Notes</h2>
                <p className="mt-2 whitespace-pre-line text-sm text-slate-700">{s.notes}</p>
              </section>
            )}
          </div>
          <aside className="space-y-6">
            <section className="card card-body border-amber-200 bg-gradient-to-br from-amber-50 to-white">
              <h2 className="section-title">Rough system size</h2>
              <p className="hint">A first guide for the sales call, not a design.</p>
              <dl className="mt-3 space-y-3">
                <div>
                  <dt className="text-xs uppercase tracking-wide text-slate-500">Roof could fit about</dt>
                  <dd className="text-2xl font-semibold text-slate-900">{byRoof ? `${byRoof} kWp` : <span className="text-base font-normal text-slate-400">Add the usable area</span>}</dd>
                </div>
                <div>
                  <dt className="text-xs uppercase tracking-wide text-slate-500">To cover monthly use</dt>
                  <dd className="text-2xl font-semibold text-slate-900">{byUse ? `${byUse} kWp` : <span className="text-base font-normal text-slate-400">Add the monthly use</span>}</dd>
                </div>
              </dl>
              <p className="mt-3 text-xs text-slate-500">
                Assumes about {M2_PER_KWP} m² of shadow-free roof per kWp and about {KWH_PER_KWP_MONTH} kWh per kWp a month.
              </p>
            </section>
            <ProjectsPanel
              projects={projects}
              startHref={canEdit && !archived ? `/app/projects/new?site_id=${s.id}` : null}
              empty="No projects for this site yet. Start one to get a generation and savings estimate."
            />
          </aside>
        </div>
      )}
    </div>
  );
}

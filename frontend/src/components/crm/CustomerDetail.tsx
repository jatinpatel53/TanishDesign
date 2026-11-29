"use client";

import { useState } from "react";

import ContactsPanel from "@/components/crm/ContactsPanel";
import CustomerForm from "@/components/crm/CustomerForm";
import CustomerTypeBadge from "@/components/crm/CustomerTypeBadge";
import SitesPanel from "@/components/crm/SitesPanel";
import ProjectsPanel from "@/components/projects/ProjectsPanel";
import Icon, { type IconName } from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { apiCall, describeError } from "@/lib/client";
import type { Customer, Site } from "@/lib/crm";
import type { ProjectSummary } from "@/lib/projects";

function Row({ icon, label, children }: { icon: IconName; label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3 py-2">
      <Icon name={icon} className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
      <div className="min-w-0">
        <dt className="text-xs uppercase tracking-wide text-slate-500">{label}</dt>
        <dd className="mt-0.5 break-words text-sm text-slate-900">{children}</dd>
      </div>
    </div>
  );
}

const none = <span className="text-slate-400">Not added</span>;

type Props = { initial: Customer; sites: Site[] | null; projects: ProjectSummary[] | null; canEdit: boolean };

export default function CustomerDetail({ initial, sites, projects, canEdit }: Props) {
  const [c, setC] = useState(initial);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const archived = c.status === "archived";

  async function setStatus(status: "active" | "archived") {
    if (status === "archived" && !window.confirm(`Archive ${c.name}? They will be hidden from the customer list, and nothing is deleted.`)) return;
    setBusy(true);
    setError(null);
    const res = await apiCall<Customer>("PATCH", `/customers/${c.id}`, { status });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setC(res.data);
  }

  const address = [c.address_line1, c.address_line2, [c.city, c.region].filter(Boolean).join(", "), c.postal_code]
    .filter(Boolean)
    .join("\n");

  return (
    <div>
      <PageHeader
        back={{ href: "/app/customers", label: "All customers" }}
        title={c.name}
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            <CustomerTypeBadge type={c.customer_type} />
            {archived && <span className="rounded-full bg-slate-200 px-2 py-0.5 text-xs font-medium text-slate-700">Archived</span>}
            <span className="text-slate-500">Added {new Date(c.created_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}</span>
          </span>
        }
        actions={
          canEdit && !editing ? (
            <>
              <button type="button" onClick={() => setEditing(true)} className="btn btn-secondary">
                <Icon name="edit" className="h-4 w-4" />
                Edit details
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
        <CustomerForm
          customer={c}
          onSaved={(n) => {
            setC(n);
            setEditing(false);
          }}
          onCancel={() => setEditing(false)}
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-3">
          <section className="card card-body lg:col-span-1">
            <h2 className="section-title">Details</h2>
            <dl className="mt-2 divide-y divide-slate-100">
              <Row icon="phone" label="Phone">
                {c.phone ? <a className="link" href={`tel:${c.phone.replace(/[^0-9+]/g, "")}`}>{c.phone}</a> : none}
              </Row>
              <Row icon="mail" label="Email">
                {c.email ? <a className="link" href={`mailto:${c.email}`}>{c.email}</a> : none}
              </Row>
              <Row icon="map" label="Billing address">
                {address ? <span className="whitespace-pre-line">{address}</span> : none}
              </Row>
              {(c.gstin || c.customer_type !== "residential") && (
                <Row icon="file" label="GSTIN">
                  {c.gstin ? <span className="font-mono">{c.gstin}</span> : none}
                </Row>
              )}
              {c.notes && (
                <Row icon="tag" label="Notes">
                  <span className="whitespace-pre-line">{c.notes}</span>
                </Row>
              )}
            </dl>
          </section>
          <div className="space-y-6 lg:col-span-2">
            <ContactsPanel customerId={c.id} initial={c.contacts} canEdit={canEdit && !archived} />
            <ProjectsPanel
              projects={projects}
              showSite
              startHref={canEdit && !archived && sites?.some((x) => x.status === "active") ? `/app/projects/new?customer_id=${c.id}` : null}
              empty={sites?.length ? "No projects yet. Start one for any of the sites below." : "Add a site first, then start a project for it."}
            />
            <SitesPanel customerId={c.id} sites={sites} canAdd={canEdit && !archived} />
          </div>
        </div>
      )}
    </div>
  );
}

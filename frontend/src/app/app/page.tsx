import Link from "next/link";
import { redirect } from "next/navigation";

import Icon, { type IconName } from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import StatCard from "@/components/ui/StatCard";
import ProjectStatusBadge from "@/components/projects/ProjectStatusBadge";
import { getMe, isPlatformAdmin, serverGet } from "@/lib/api";
import { fmtDecimal } from "@/lib/crm";
import { type ProjectPage, SYSTEM_TYPE_LABEL } from "@/lib/projects";
import { CATALOGUE_APPROVER_ROLES, CATALOGUE_EDITOR_ROLES, CRM_WRITER_ROLES, MANAGER_ROLES, ROLE_LABEL, SOURCING_WRITER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

type Summary = {
  members: number;
  products: number;
  approved_products: number;
  versions_in_review: number;
  suppliers: number;
  current_prices: number;
  imports_waiting: number;
  customers: number;
  sites: number;
  projects: number;
  pipeline_kwp: string;
  revisions_in_review: number;
  leads_open: number;
  lead_follow_ups_due: number;
};

function greeting(): string {
  // Server renders in UTC on Cloud Run; greet by Indian time.
  const hour = Number(new Date().toLocaleString("en-IN", { hour: "numeric", hourCycle: "h23", timeZone: "Asia/Kolkata" }));
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

type Step = { done: boolean; title: string; text: string; href: string; cta: string; icon: IconName };

export default async function Dashboard() {
  const me = await getMe();
  if (!me) redirect("/login");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  const first = me.user.full_name.split(/\s+/)[0];

  if (!mine) {
    // The platform owner's login has no company of its own: send it straight to the console.
    if (await isPlatformAdmin()) redirect("/app/platform");
    return (
      <div>
        <PageHeader title={`${greeting()}, ${first}`} />
        <p className="card card-body text-slate-600">You are not a member of any organization. Ask an admin for an invitation.</p>
      </div>
    );
  }

  // Supplier accounts have their own dashboard.
  if (mine.organization_kind === "supplier") redirect("/app/supplier");

  const [s, recent] = await Promise.all([
    serverGet<Summary>("/organization/summary"),
    serverGet<ProjectPage>("/projects?state=all&limit=5"),
  ]);
  const role = mine.role;
  const steps: Step[] = [
    ...(CRM_WRITER_ROLES.has(role)
      ? [
          {
            done: (s?.customers ?? 0) > 0,
            title: "Add your first customer",
            text: "Keep each customer's contacts and billing details ready for proposals.",
            href: "/app/customers/new",
            cta: "Add a customer",
            icon: "building" as IconName,
          },
          {
            done: (s?.projects ?? 0) > 0 || (recent?.items.length ?? 0) > 0,
            title: "Start your first project",
            text: "Pick a customer site, choose the system type and get a first savings estimate.",
            href: "/app/projects/new",
            cta: "Start a project",
            icon: "sun" as IconName,
          },
        ]
      : []),
    ...(CATALOGUE_EDITOR_ROLES.has(role)
      ? [
          {
            done: (s?.products ?? 0) > 0,
            title: "Add your products",
            text: "Add modules, inverters and BOS items one by one, or import a spreadsheet.",
            href: "/app/catalogue/import",
            cta: "Import products",
            icon: "box" as IconName,
          },
        ]
      : []),
    ...(SOURCING_WRITER_ROLES.has(role)
      ? [
          {
            done: (s?.suppliers ?? 0) > 0,
            title: "Add your suppliers",
            text: "Keep supplier prices with validity dates, so quotes always use current prices.",
            href: "/app/suppliers",
            cta: "Add a supplier",
            icon: "truck" as IconName,
          },
        ]
      : []),
    ...(MANAGER_ROLES.has(role)
      ? [
          {
            done: (s?.members ?? 0) > 1,
            title: "Invite your team",
            text: "Designers, sales and procurement each get just the access they need.",
            href: "/app/members",
            cta: "Invite people",
            icon: "users" as IconName,
          },
        ]
      : []),
  ];
  const remaining = steps.filter((x) => !x.done);

  return (
    <div className="space-y-8">
      <PageHeader
        title={`${greeting()}, ${first}`}
        description={`${mine.organization_name} · ${ROLE_LABEL[role] ?? role}`}
        actions={
          CRM_WRITER_ROLES.has(role) ? (
            <>
              <Link href="/app/leads/new" className="btn btn-secondary">
                <Icon name="funnel" className="h-4 w-4" />
                Add lead
              </Link>
              <Link href="/app/customers/new" className="btn btn-secondary">
                <Icon name="building" className="h-4 w-4" />
                Add customer
              </Link>
              <Link href="/app/projects/new" className="btn btn-primary">
                <Icon name="plus" className="h-4 w-4" />
                Start project
              </Link>
            </>
          ) : (
            CATALOGUE_EDITOR_ROLES.has(role) && (
              <Link href="/app/catalogue/new" className="btn btn-primary">
                <Icon name="plus" className="h-4 w-4" />
                Add product
              </Link>
            )
          )
        }
      />

      {s && (
        <section aria-label="Overview" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <StatCard
            label="Open leads"
            value={s.leads_open}
            icon="funnel"
            tone={s.lead_follow_ups_due > 0 ? "sun" : "brand"}
            href={s.lead_follow_ups_due > 0 ? "/app/leads?due=today" : "/app/leads"}
            hint={s.lead_follow_ups_due === 1 ? "1 follow-up due today" : `${s.lead_follow_ups_due} follow-ups due today`}
          />
          <StatCard
            label="Open projects"
            value={s.projects}
            icon="sun"
            tone="sun"
            href="/app/projects"
            hint={`${fmtDecimal(s.pipeline_kwp)} kWp in the pipeline`}
          />
          <StatCard
            label="Designs in engineering review"
            value={s.revisions_in_review}
            icon="shield"
            tone={s.revisions_in_review > 0 ? "sun" : "slate"}
            href="/app/projects"
          />
          <StatCard label="Customers" value={s.customers} icon="building" href="/app/customers" hint={s.sites === 1 ? "1 site" : `${s.sites} sites`} />
          <StatCard label="Products" value={s.products} icon="box" href="/app/catalogue?scope=organization" hint={`${s.approved_products} approved`} />
          <StatCard
            label="Products waiting for review"
            value={s.versions_in_review}
            icon="check"
            tone={s.versions_in_review > 0 ? "sun" : "slate"}
            href={CATALOGUE_APPROVER_ROLES.has(role) ? "/app/catalogue/review" : undefined}
          />
          <StatCard label="Suppliers" value={s.suppliers} icon="truck" href="/app/suppliers" hint={`${s.current_prices} current prices`} />
        </section>
      )}

      {remaining.length > 0 && (
        <section className="card">
          <div className="border-b border-slate-100 px-6 py-4">
            <h2 className="section-title">Get set up</h2>
            <p className="text-sm text-slate-500">
              {steps.length - remaining.length} of {steps.length} done. These make the design and proposal steps faster later.
            </p>
          </div>
          <ul className="divide-y divide-slate-100">
            {steps.map((st) => (
              <li key={st.title} className="flex flex-wrap items-center gap-4 px-6 py-4">
                <span
                  className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${
                    st.done ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-500"
                  }`}
                >
                  <Icon name={st.done ? "check" : st.icon} className="h-[18px] w-[18px]" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className={`font-medium ${st.done ? "text-slate-400 line-through" : "text-slate-900"}`}>{st.title}</p>
                  <p className="text-sm text-slate-500">{st.text}</p>
                </div>
                {!st.done && (
                  <Link href={st.href} className="btn btn-secondary">
                    {st.cta}
                  </Link>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {recent && recent.items.length > 0 && (
        <section className="card overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
            <h2 className="section-title">Recent projects</h2>
            <Link href="/app/projects?state=all" className="link text-sm">See all</Link>
          </div>
          <ul className="divide-y divide-slate-100">
            {recent.items.map((p) => (
              <li key={p.id}>
                <Link href={`/app/projects/${p.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-6 py-3 hover:bg-slate-50">
                  <span className="w-20 font-mono text-xs text-slate-500">{p.code}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium text-slate-900">{p.name}</span>
                    <span className="block truncate text-xs text-slate-500">
                      {p.customer_name} · {SYSTEM_TYPE_LABEL[p.system_type]}
                    </span>
                  </span>
                  <span className="w-24 text-right text-sm tabular-nums text-slate-700">{p.capacity_kwp ? `${fmtDecimal(p.capacity_kwp)} kWp` : "Size not set"}</span>
                  <ProjectStatusBadge status={p.status} />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-5">
        {[
          { icon: "funnel" as IconName, title: "Leads", text: "Follow up every enquiry until it becomes a project.", href: "/app/leads" },
          { icon: "sun" as IconName, title: "Projects", text: "Follow every proposal from first estimate to released design.", href: "/app/projects" },
          { icon: "building" as IconName, title: "Customers", text: "Find a customer and the right person to call.", href: "/app/customers" },
          { icon: "box" as IconName, title: "Product catalogue", text: "Search approved specifications and datasheets.", href: "/app/catalogue" },
          { icon: "truck" as IconName, title: "Suppliers and prices", text: "Compare current supplier prices by region.", href: "/app/suppliers" },
        ].map((c) => (
          <Link key={c.title} href={c.href} className="card card-body group transition-shadow hover:shadow-md">
            <Icon name={c.icon} className="h-6 w-6 text-brand" />
            <p className="mt-3 font-semibold text-slate-900">{c.title}</p>
            <p className="mt-1 text-sm text-slate-500">{c.text}</p>
            <span className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-brand">
              Open <Icon name="arrow" className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
            </span>
          </Link>
        ))}
      </section>

      {me.memberships.length > 1 && (
        <section>
          <h2 className="section-title">Your organizations</h2>
          <ul className="card mt-3 divide-y divide-slate-100">
            {me.memberships.map((m) => (
              <li key={m.organization_id} className="flex items-center justify-between px-5 py-3 text-sm">
                <span className="font-medium text-slate-800">
                  {m.organization_name}
                  {m.organization_id === me.active_organization_id && (
                    <span className="ml-2 rounded-full bg-brand-soft px-2 py-0.5 text-xs text-brand-dark">active</span>
                  )}
                </span>
                <span className="text-slate-500">{ROLE_LABEL[m.role] ?? m.role}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

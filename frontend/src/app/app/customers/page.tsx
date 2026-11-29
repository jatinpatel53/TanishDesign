import Link from "next/link";
import { redirect } from "next/navigation";

import CustomerList from "@/components/crm/CustomerList";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { CustomerPage } from "@/lib/crm";
import { CRM_WRITER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

type Search = { q?: string; state?: string };

export default async function CustomersPage({ searchParams }: { searchParams: Promise<Search> }) {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/customers");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");

  const sp = await searchParams;
  const filters = new URLSearchParams();
  if (sp.q?.trim()) filters.set("q", sp.q.trim().slice(0, 100));
  if (sp.state === "archived" || sp.state === "all") filters.set("state", sp.state);
  const query = filters.toString();
  const page = await serverGet<CustomerPage>(`/customers${query ? `?${query}` : ""}`);
  const canEdit = CRM_WRITER_ROLES.has(mine.role);

  return (
    <div>
      <PageHeader
        title="Customers"
        description="Homeowners, businesses and institutions you design and quote for, with the people you speak to."
        actions={
          <>
            {mine.role !== "viewer" && (
              <a href={`/api/v1/customers/export.csv${query ? `?${query}` : ""}`} className="btn btn-secondary">
                <Icon name="download" className="h-4 w-4" />
                Export CSV
              </a>
            )}
            {canEdit && (
              <Link href="/app/customers/new" className="btn btn-primary">
                <Icon name="plus" className="h-4 w-4" />
                Add customer
              </Link>
            )}
          </>
        }
      />

      <form method="get" className="card card-body flex flex-wrap items-end gap-3" role="search">
        <label className="field-label min-w-[16rem] flex-1">
          Search
          <span className="relative block">
            <Icon name="search" className="pointer-events-none absolute left-3 top-1/2 mt-0.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input name="q" defaultValue={sp.q ?? ""} placeholder="Name, phone, email, city, GSTIN or contact" className="input pl-9" />
          </span>
        </label>
        <label className="field-label">
          Show
          <select name="state" defaultValue={sp.state ?? "active"} className="input">
            <option value="active">Active customers</option>
            <option value="archived">Archived</option>
            <option value="all">All</option>
          </select>
        </label>
        <button type="submit" className="btn btn-secondary">Apply</button>
      </form>

      {page ? (
        <CustomerList key={query} initial={page} query={query} filtered={query.length > 0} canEdit={canEdit} />
      ) : (
        <p className="alert-error mt-6">Customers could not be loaded.</p>
      )}
    </div>
  );
}

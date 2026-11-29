import { redirect } from "next/navigation";

import SiteList from "@/components/crm/SiteList";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { SitePage } from "@/lib/crm";

export const dynamic = "force-dynamic";

type Search = { q?: string; state?: string };

export default async function SitesPage({ searchParams }: { searchParams: Promise<Search> }) {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/sites");
  const sp = await searchParams;
  const filters = new URLSearchParams();
  if (sp.q?.trim()) filters.set("q", sp.q.trim().slice(0, 100));
  if (sp.state === "archived" || sp.state === "all") filters.set("state", sp.state);
  const query = filters.toString();
  const page = await serverGet<SitePage>(`/sites${query ? `?${query}` : ""}`);

  return (
    <div>
      <PageHeader title="Sites" description="Every rooftop and ground site across your customers. Add a new site from the customer's page." />
      <form method="get" className="card card-body flex flex-wrap items-end gap-3" role="search">
        <label className="field-label min-w-[16rem] flex-1">
          Search
          <span className="relative block">
            <Icon name="search" className="pointer-events-none absolute left-3 top-1/2 mt-0.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input name="q" defaultValue={sp.q ?? ""} placeholder="Site, customer, city, PIN or consumer number" className="input pl-9" />
          </span>
        </label>
        <label className="field-label">
          Show
          <select name="state" defaultValue={sp.state ?? "active"} className="input">
            <option value="active">Active sites</option>
            <option value="archived">Archived</option>
            <option value="all">All</option>
          </select>
        </label>
        <button type="submit" className="btn btn-secondary">Apply</button>
      </form>
      {page ? (
        <SiteList key={query} initial={page} query={query} filtered={query.length > 0} />
      ) : (
        <p className="alert-error mt-6">Sites could not be loaded.</p>
      )}
    </div>
  );
}

import Link from "next/link";
import { redirect } from "next/navigation";

import ProductList from "@/components/catalogue/ProductList";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { Category, ProductPage } from "@/lib/catalogue";
import { CATALOGUE_EDITOR_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

type Search = { q?: string; category?: string; scope?: string };

export default async function CataloguePage({ searchParams }: { searchParams: Promise<Search> }) {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/catalogue");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");

  const sp = await searchParams;
  const filters = new URLSearchParams();
  if (sp.q?.trim()) filters.set("q", sp.q.trim().slice(0, 100));
  if (sp.category) filters.set("category", sp.category);
  if (sp.scope === "organization" || sp.scope === "global") filters.set("scope", sp.scope);
  const query = filters.toString();
  // Export takes the category and source filters (search text is not applied to exports).
  const exportFilters = new URLSearchParams(filters);
  exportFilters.delete("q");
  const exportQuery = exportFilters.toString();

  const [categories, page] = await Promise.all([
    serverGet<Category[]>("/catalogue/categories"),
    serverGet<ProductPage>(`/catalogue/products${query ? `?${query}` : ""}`),
  ]);
  const canEdit = CATALOGUE_EDITOR_ROLES.has(mine.role);
  const filtered = query.length > 0;

  return (
    <div>
      <PageHeader
        title="Products"
        description="Your company's products plus the shared global catalogue. Only approved specifications are used in designs."
        actions={
          <>
            <a href={`/api/v1/catalogue/export.csv${exportQuery ? `?${exportQuery}` : ""}`} className="btn btn-secondary">
              <Icon name="download" className="h-4 w-4" />
              Export CSV
            </a>
            {canEdit && (
              <Link href="/app/catalogue/import" className="btn btn-secondary">
                <Icon name="upload" className="h-4 w-4" />
                Import
              </Link>
            )}
            {canEdit && (
              <Link href="/app/catalogue/new" className="btn btn-primary">
                <Icon name="plus" className="h-4 w-4" />
                Add product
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
            <input name="q" defaultValue={sp.q ?? ""} placeholder="Model, maker, part number or SKU" className="input pl-9" />
          </span>
        </label>
        <label className="field-label">
          Category
          <select name="category" defaultValue={sp.category ?? ""} className="input">
            <option value="">All categories</option>
            {(categories ?? []).map((c) => (
              <option key={c.code} value={c.code}>{c.name}</option>
            ))}
          </select>
        </label>
        <label className="field-label">
          Source
          <select name="scope" defaultValue={sp.scope ?? ""} className="input">
            <option value="">Ours and global</option>
            <option value="organization">Ours only</option>
            <option value="global">Global only</option>
          </select>
        </label>
        <button type="submit" className="btn btn-secondary">Apply</button>
        {filtered && <Link href="/app/catalogue" className="btn btn-ghost">Clear</Link>}
      </form>

      {page ? (
        <ProductList key={query} initial={page} query={query} filtered={filtered} canEdit={canEdit} />
      ) : (
        <p className="mt-6 text-slate-600">The catalogue could not be loaded.</p>
      )}
    </div>
  );
}

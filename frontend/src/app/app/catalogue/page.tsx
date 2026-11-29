import Link from "next/link";
import { redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
import ProductList from "@/components/catalogue/ProductList";
import { getMe, serverGet } from "@/lib/api";
import type { Category, ProductPage } from "@/lib/catalogue";
import { CATALOGUE_EDITOR_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

type Search = { q?: string; category?: string; scope?: string };
const input = "rounded-md border border-slate-300 px-2 py-1.5";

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
    <main className="mx-auto max-w-5xl px-6 py-10">
      <AppHeader me={me} />
      <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Catalogue</h1>
          <p className="mt-1 text-sm text-slate-500">
            Your company&apos;s products plus the shared global catalogue. Only approved specifications are used in designs.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <a
            href={`/api/v1/catalogue/export.csv${exportQuery ? `?${exportQuery}` : ""}`}
            className="rounded-md border border-slate-300 px-3 py-2 text-sm hover:bg-slate-50"
          >
            Export CSV
          </a>
          {canEdit && (
            <Link href="/app/catalogue/import" className="rounded-md border border-slate-300 px-3 py-2 text-sm hover:bg-slate-50">
              Import
            </Link>
          )}
          {canEdit && (
            <Link href="/app/catalogue/new" className="rounded-md bg-brand px-3 py-2 text-sm font-medium text-white hover:opacity-90">
              Add product
            </Link>
          )}
        </div>
      </div>

      <form method="get" className="mt-6 flex flex-wrap items-end gap-3" role="search">
        <label className="flex flex-col text-sm">
          <span className="text-slate-600">Search</span>
          <input name="q" defaultValue={sp.q ?? ""} placeholder="Model, maker, part number or SKU" className={`${input} w-72`} />
        </label>
        <label className="flex flex-col text-sm">
          <span className="text-slate-600">Category</span>
          <select name="category" defaultValue={sp.category ?? ""} className={input}>
            <option value="">All categories</option>
            {(categories ?? []).map((c) => (
              <option key={c.code} value={c.code}>{c.name}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col text-sm">
          <span className="text-slate-600">Source</span>
          <select name="scope" defaultValue={sp.scope ?? ""} className={input}>
            <option value="">Ours and global</option>
            <option value="organization">Ours only</option>
            <option value="global">Global only</option>
          </select>
        </label>
        <button type="submit" className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50">Apply</button>
        {filtered && <Link href="/app/catalogue" className="text-sm text-brand hover:underline">Clear</Link>}
      </form>

      {page ? (
        <ProductList key={query} initial={page} query={query} filtered={filtered} canEdit={canEdit} />
      ) : (
        <p className="mt-6 text-slate-600">The catalogue could not be loaded.</p>
      )}
    </main>
  );
}

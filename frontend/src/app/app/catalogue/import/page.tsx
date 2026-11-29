import Link from "next/link";
import { redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
import ImportUpload from "@/components/imports/ImportUpload";
import { ImportStatusBadge } from "@/components/imports/ImportStatusBadge";
import { getMe, serverGet } from "@/lib/api";
import type { Category } from "@/lib/catalogue";
import type { ImportPage } from "@/lib/imports";
import { CATALOGUE_EDITOR_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

// Rendered on the server (UTC on Cloud Run), so the time zone is set explicitly.
const when = (iso: string) =>
  `${new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" })} IST`;

export default async function ImportPageView() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/catalogue/import");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!CATALOGUE_EDITOR_ROLES.has(mine.role)) redirect("/app/catalogue");

  const [categories, imports] = await Promise.all([
    serverGet<Category[]>("/catalogue/categories"),
    serverGet<ImportPage>("/catalogue/imports?limit=20"),
  ]);

  return (
    <main className="mx-auto max-w-5xl px-6 py-10">
      <AppHeader me={me} />
      <p className="mt-8 text-sm">
        <Link href="/app/catalogue" className="text-brand hover:underline">
          ← Catalogue
        </Link>
      </p>
      <h1 className="mt-2 text-2xl font-semibold">Import products</h1>
      <p className="mt-1 text-sm text-slate-500">
        Add many products at once from a spreadsheet. You see every row checked before anything is saved. Imported products
        start as drafts and still go through review.
      </p>

      <section className="mt-6 rounded-lg border border-slate-200 p-5">
        <h2 className="font-medium">1. Get the template</h2>
        <p className="mt-1 text-sm text-slate-600">
          One row per product. Leave a cell blank when a value is not known. Use . for decimals and yes or no for yes/no fields.
        </p>
        <form method="get" action="/api/v1/catalogue/imports/template.csv" className="mt-3 flex flex-wrap items-end gap-3">
          <label className="flex flex-col text-sm">
            <span className="text-slate-600">Category</span>
            <select name="category" className="rounded-md border border-slate-300 px-2 py-1.5" defaultValue="pv_module">
              {(categories ?? []).map((c) => (
                <option key={c.code} value={c.code}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50">
            Download template (CSV)
          </button>
        </form>

        <h2 className="mt-6 font-medium">2. Upload your file</h2>
        <ImportUpload />
      </section>

      <section className="mt-8">
        <h2 className="text-lg font-medium">Recent imports</h2>
        {imports && imports.items.length > 0 ? (
          <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  <th scope="col" className="px-4 py-2 font-medium">File</th>
                  <th scope="col" className="px-4 py-2 font-medium">Status</th>
                  <th scope="col" className="px-4 py-2 font-medium">Rows</th>
                  <th scope="col" className="px-4 py-2 font-medium">Uploaded</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {imports.items.map((j) => (
                  <tr key={j.id}>
                    <td className="px-4 py-2">
                      <Link href={`/app/catalogue/import/${j.id}`} className="font-medium text-brand hover:underline">
                        {j.filename}
                      </Link>
                    </td>
                    <td className="px-4 py-2">
                      <ImportStatusBadge status={j.status} />
                    </td>
                    <td className="px-4 py-2 text-slate-600">
                      {j.status === "published"
                        ? `${j.created_rows} created`
                        : j.status === "failed"
                          ? "—"
                          : `${j.valid_rows} ready, ${j.error_rows} to fix, ${j.duplicate_rows} existing`}
                    </td>
                    <td className="px-4 py-2 text-slate-600">{when(j.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-2 text-sm text-slate-600">No imports yet.</p>
        )}
      </section>
    </main>
  );
}

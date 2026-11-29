import Link from "next/link";
import { redirect } from "next/navigation";
import PageHeader from "@/components/ui/PageHeader";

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
    <div>
      <PageHeader
        back={{ href: "/app/catalogue", label: "Products" }}
        title="Import products"
        description="Add many products at once from a spreadsheet. You see every row checked before anything is saved. Imported products start as drafts and still go through review."
      />

      <section className="card card-body">
        <h2 className="section-title">1. Get the template</h2>
        <p className="mt-1 text-sm text-slate-600">
          One row per product. Leave a cell blank when a value is not known. Use . for decimals and yes or no for yes/no fields.
        </p>
        <form method="get" action="/api/v1/catalogue/imports/template.csv" className="mt-3 flex flex-wrap items-end gap-3">
          <label className="field-label">
            Category
            <select name="category" className="input" defaultValue="pv_module">
              {(categories ?? []).map((c) => (
                <option key={c.code} value={c.code}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="btn btn-secondary">
            Download template (CSV)
          </button>
        </form>

        <h2 className="section-title mt-8">2. Upload your file</h2>
        <ImportUpload />
      </section>

      <section className="mt-8">
        <h2 className="section-title">Recent imports</h2>
        {imports && imports.items.length > 0 ? (
          <div className="card mt-3 overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">File</th>
                  <th scope="col">Status</th>
                  <th scope="col">Rows</th>
                  <th scope="col">Uploaded</th>
                </tr>
              </thead>
              <tbody>
                {imports.items.map((j) => (
                  <tr key={j.id}>
                    <td>
                      <Link href={`/app/catalogue/import/${j.id}`} className="link">
                        {j.filename}
                      </Link>
                    </td>
                    <td>
                      <ImportStatusBadge status={j.status} />
                    </td>
                    <td className="text-slate-600">
                      {j.status === "published"
                        ? `${j.created_rows} created`
                        : j.status === "failed"
                          ? "—"
                          : `${j.valid_rows} ready, ${j.error_rows} to fix, ${j.duplicate_rows} existing`}
                    </td>
                    <td className="text-slate-600">{when(j.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-2 text-sm text-slate-600">No imports yet.</p>
        )}
      </section>
    </div>
  );
}

import { notFound, redirect } from "next/navigation";
import PageHeader from "@/components/ui/PageHeader";

import ImportReview from "@/components/imports/ImportReview";
import { getMe, serverGet } from "@/lib/api";
import type { ImportJob, ImportRowPage } from "@/lib/imports";
import { CATALOGUE_EDITOR_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function ImportDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/catalogue/import/${encodeURIComponent(id)}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!CATALOGUE_EDITOR_ROLES.has(mine.role)) redirect("/app/catalogue");
  if (!UUID.test(id)) notFound();

  const job = await serverGet<ImportJob>(`/catalogue/imports/${id}`).catch(() => null);
  if (!job) notFound();
  const rows = (await serverGet<ImportRowPage>(`/catalogue/imports/${id}/rows?limit=100`)) ?? { items: [], next_after: null };

  return (
    <div>
      <PageHeader back={{ href: "/app/catalogue/import", label: "Imports" }} title={<span className="break-all">{job.filename}</span>} />
      <ImportReview key={`${job.status}-${job.created_rows}`} job={job} initial={rows} />
    </div>
  );
}

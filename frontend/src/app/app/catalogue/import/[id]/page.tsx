import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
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
    <main className="mx-auto max-w-5xl px-6 py-10">
      <AppHeader me={me} />
      <p className="mt-8 text-sm">
        <Link href="/app/catalogue/import" className="text-brand hover:underline">
          ← Imports
        </Link>
      </p>
      <h1 className="mt-2 break-all text-2xl font-semibold">{job.filename}</h1>
      <ImportReview key={`${job.status}-${job.created_rows}`} job={job} initial={rows} />
    </main>
  );
}

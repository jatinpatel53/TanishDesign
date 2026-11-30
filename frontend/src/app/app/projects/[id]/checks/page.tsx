import { notFound, redirect } from "next/navigation";

import StringCheck from "@/components/engineering/StringCheck";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { DesignResponse } from "@/lib/design";
import type { Run, RunSummary } from "@/lib/engineering";
import type { Project } from "@/lib/projects";
import { CRM_WRITER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";
export const metadata = { title: "String check" };

export default async function ChecksPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<{ revision?: string }> }) {
  const { id } = await params;
  const { revision } = await searchParams;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/projects/${id}/checks`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const project = await serverGet<Project>(`/projects/${id}`);
  if (!project) notFound();
  const wanted = revision && /^\d{1,4}$/.test(revision) ? Number(revision) : project.current_revision.revision_number;
  if (!project.revisions.some((r) => r.revision_number === wanted)) notFound();
  const [design, runs] = await Promise.all([
    serverGet<DesignResponse>(`/projects/${id}/revisions/${wanted}/design`),
    serverGet<RunSummary[]>(`/projects/${id}/string-checks`),
  ]);
  if (!design) notFound();
  const latest = (runs ?? []).find((r) => r.revision_number === wanted);
  const run = latest ? await serverGet<Run>(`/projects/${id}/string-checks/${latest.id}`) : null;
  const m = design.design.module;
  return (
    <>
      <PageHeader
        back={{ href: `/app/projects/${id}`, label: project.name }}
        title="String check"
        description={`Check the strings of ${project.code}, revision ${wanted}, against the module and inverter datasheets: voltage at the coldest and hottest cell temperature, MPPT window, and current per MPPT.`}
      />
      <StringCheck
        key={`${id}-${wanted}`}
        projectId={id}
        revisionNumber={wanted}
        moduleName={m?.name ?? null}
        moduleFromCatalogue={Boolean(m?.product_id && m?.spec_version_id)}
        layoutModules={design.analysis.module_count}
        canRun={CRM_WRITER_ROLES.has(mine.role)}
        initialRuns={runs ?? []}
        initialRun={run}
      />
    </>
  );
}

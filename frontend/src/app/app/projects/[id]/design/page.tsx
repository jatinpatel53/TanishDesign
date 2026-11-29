import { notFound, redirect } from "next/navigation";

import DesignStudio from "@/components/design/DesignStudio";
import { getMe, serverGet } from "@/lib/api";
import type { DesignResponse } from "@/lib/design";
import type { Project } from "@/lib/projects";
import { CRM_WRITER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";
export const metadata = { title: "Roof layout" };

export default async function DesignPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<{ revision?: string }> }) {
  const { id } = await params;
  const { revision } = await searchParams;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/projects/${id}/design`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const project = await serverGet<Project>(`/projects/${id}`);
  if (!project) notFound();
  const wanted = revision && /^\d{1,4}$/.test(revision) ? Number(revision) : project.current_revision.revision_number;
  const rev = project.revisions.find((r) => r.revision_number === wanted);
  if (!rev) notFound();
  const design = await serverGet<DesignResponse>(`/projects/${id}/revisions/${wanted}/design`);
  if (!design) notFound();
  return (
    <DesignStudio
      key={`${project.id}-${wanted}-${design.lock_version}`}
      projectId={project.id}
      projectName={project.name}
      projectCode={project.code}
      revisionStatus={rev.status}
      canEdit={CRM_WRITER_ROLES.has(mine.role)}
      initial={design}
    />
  );
}

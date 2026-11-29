import { notFound, redirect } from "next/navigation";

import ProjectWorkspace from "@/components/projects/ProjectWorkspace";
import { getMe, serverGet } from "@/lib/api";
import type { Project } from "@/lib/projects";
import { CRM_WRITER_ROLES, PROJECT_REVIEWER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/projects/${id}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const project = await serverGet<Project>(`/projects/${id}`);
  if (!project) notFound();
  return (
    <ProjectWorkspace
      key={project.id}
      initial={project}
      canEdit={CRM_WRITER_ROLES.has(mine.role)}
      canReview={PROJECT_REVIEWER_ROLES.has(mine.role)}
    />
  );
}

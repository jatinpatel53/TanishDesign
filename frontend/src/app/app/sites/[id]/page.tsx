import { notFound, redirect } from "next/navigation";

import SiteDetail from "@/components/crm/SiteDetail";
import { getMe, serverGet } from "@/lib/api";
import type { Site } from "@/lib/crm";
import type { ProjectPage } from "@/lib/projects";
import { CRM_WRITER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function SitePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/sites/${id}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const [site, projects] = await Promise.all([
    serverGet<Site>(`/sites/${id}`),
    serverGet<ProjectPage>(`/projects?site_id=${id}&state=all&limit=100`),
  ]);
  if (!site) notFound();
  return <SiteDetail key={site.id} initial={site} projects={projects ? projects.items : null} canEdit={CRM_WRITER_ROLES.has(mine.role)} />;
}

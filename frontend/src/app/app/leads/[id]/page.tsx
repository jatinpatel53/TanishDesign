import { notFound, redirect } from "next/navigation";

import LeadDetail from "@/components/leads/LeadDetail";
import { getMe, type Member, serverGet } from "@/lib/api";
import { type Lead, LEAD_WRITER_ROLES } from "@/lib/leads";
import { MANAGER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function LeadPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/leads/${id}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const [lead, members] = await Promise.all([serverGet<Lead>(`/leads/${id}`), serverGet<Member[]>("/organization/members")]);
  if (!lead) notFound();
  return (
    <LeadDetail
      key={lead.id}
      initial={lead}
      members={members ?? []}
      meId={me.user.id}
      canEdit={LEAD_WRITER_ROLES.has(mine.role)}
      canDelete={MANAGER_ROLES.has(mine.role)}
    />
  );
}
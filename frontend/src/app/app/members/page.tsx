import { redirect } from "next/navigation";
import PageHeader from "@/components/ui/PageHeader";

import MembersPanel from "@/components/MembersPanel";
import { getMe, serverGet, type Invitation, type Member } from "@/lib/api";
import { MANAGER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function MembersPage() {
  const me = await getMe();
  if (!me) redirect("/login");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");

  const canManage = MANAGER_ROLES.has(mine.role);
  const [members, invitations] = await Promise.all([
    serverGet<Member[]>("/organization/members"),
    canManage ? serverGet<Invitation[]>("/organization/invitations") : Promise.resolve([]),
  ]);

  return (
    <div>
      <PageHeader title="Team" description={`People in ${mine.organization_name} and what each of them can do.`} />
      <MembersPanel
        members={members ?? []}
        invitations={invitations ?? []}
        myUserId={me.user.id}
        myRole={mine.role}
      />
    </div>
  );
}

import { redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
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
    <main className="mx-auto max-w-3xl px-6 py-10">
      <AppHeader me={me} />
      <h1 className="mt-8 text-2xl font-semibold">Members of {mine.organization_name}</h1>
      <MembersPanel
        members={members ?? []}
        invitations={invitations ?? []}
        myUserId={me.user.id}
        myRole={mine.role}
      />
    </main>
  );
}

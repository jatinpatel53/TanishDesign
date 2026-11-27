import { redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
import AuditLog from "@/components/AuditLog";
import { getMe, serverGet, type AuditPage } from "@/lib/api";
import { MANAGER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function AuditPageView() {
  const me = await getMe();
  if (!me) redirect("/login");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");

  const canView = MANAGER_ROLES.has(mine.role);
  const page = canView ? await serverGet<AuditPage>("/organization/audit-events") : null;

  return (
    <main className="mx-auto max-w-3xl px-6 py-10">
      <AppHeader me={me} />
      <h1 className="mt-8 text-2xl font-semibold">Activity log</h1>
      <p className="mt-1 text-sm text-slate-500">Who changed what in {mine.organization_name}. Entries cannot be edited or deleted.</p>
      {page ? (
        <AuditLog initial={page} />
      ) : (
        <p className="mt-6 text-slate-600">Only owners and admins can see the activity log.</p>
      )}
    </main>
  );
}

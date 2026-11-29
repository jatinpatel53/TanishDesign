import { redirect } from "next/navigation";
import PageHeader from "@/components/ui/PageHeader";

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
    <div>
      <PageHeader title="Activity log" description={`Who changed what in ${mine.organization_name}. Entries cannot be edited or deleted.`} />
      {page ? (
        <AuditLog initial={page} />
      ) : (
        <p className="text-slate-600">Only owners and admins can see the activity log.</p>
      )}
    </div>
  );
}

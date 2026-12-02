import { redirect } from "next/navigation";

import LeadForm from "@/components/leads/LeadForm";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, type Member, serverGet } from "@/lib/api";
import { LEAD_WRITER_ROLES } from "@/lib/leads";

export const dynamic = "force-dynamic";

export default async function NewLeadPage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/leads/new");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || !LEAD_WRITER_ROLES.has(mine.role)) redirect("/app/leads");
  const members = (await serverGet<Member[]>("/organization/members")) ?? [];

  return (
    <div className="max-w-5xl">
      <PageHeader back={{ href: "/app/leads", label: "Leads" }} title="Add lead" description="Only the name is needed. Add a mobile number so the team can call back." />
      <LeadForm members={members} meId={me.user.id} />
    </div>
  );
}
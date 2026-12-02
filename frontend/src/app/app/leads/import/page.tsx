import { redirect } from "next/navigation";

import LeadImport from "@/components/leads/LeadImport";
import PageHeader from "@/components/ui/PageHeader";
import { getMe } from "@/lib/api";
import { LEAD_WRITER_ROLES } from "@/lib/leads";

export default async function ImportLeadsPage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/leads/import");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || !LEAD_WRITER_ROLES.has(mine.role)) redirect("/app/leads");
  return (
    <div className="max-w-4xl">
      <PageHeader
        back={{ href: "/app/leads", label: "Leads" }}
        title="Import leads"
        description="Bring in leads from a spreadsheet, an ad campaign or a lead portal export. People who are already open leads are skipped."
      />
      <LeadImport />
    </div>
  );
}
import { redirect } from "next/navigation";

import BrandingForm from "@/components/branding/BrandingForm";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { Branding } from "@/lib/boms";
import { MANAGER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";
export const metadata = { title: "Branding" };

export default async function BrandingPage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/branding");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const branding = await serverGet<Branding>("/organization/branding");
  return (
    <>
      <PageHeader
        title="Branding"
        description="The name, logo, colours and contact details printed on customer proposals and BOM files. Documents already made keep the branding they were made with."
      />
      <BrandingForm initial={branding} orgName={mine.organization_name} canEdit={MANAGER_ROLES.has(mine.role)} />
    </>
  );
}

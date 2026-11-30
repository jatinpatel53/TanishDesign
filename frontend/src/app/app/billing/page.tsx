import { redirect } from "next/navigation";

import BillingPanel from "@/components/billing/BillingPanel";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { Billing } from "@/lib/billing";
import { MANAGER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";
export const metadata = { title: "Plan & billing" };

type Props = { searchParams: Promise<{ test_checkout?: string }> };

export default async function BillingPage({ searchParams }: Props) {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/billing");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const billing = await serverGet<Billing>("/organization/billing");
  if (!billing) redirect("/app");
  const { test_checkout } = await searchParams;
  return (
    <>
      <PageHeader
        title="Plan & billing"
        description="Your company's plan, what it allows, and how much of it is in use. Limits are checked when someone adds a member, opens a project or makes a document."
      />
      <BillingPanel billing={billing} canManage={MANAGER_ROLES.has(mine.role)} checkoutId={test_checkout ?? null} />
    </>
  );
}

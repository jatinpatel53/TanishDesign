import { notFound } from "next/navigation";

import PlatformConsole from "@/components/billing/PlatformConsole";
import PageHeader from "@/components/ui/PageHeader";
import { isPlatformAdmin, serverGet } from "@/lib/api";
import type { OrgRow, PaymentEvent, Plan } from "@/lib/billing";
import type { PlatformJnm } from "@/lib/jnm";

export const dynamic = "force-dynamic";
export const metadata = { title: "Plans & companies" };

export default async function PlatformPage() {
  if (!(await isPlatformAdmin())) notFound();
  const [plans, orgs, events, jnm] = await Promise.all([
    serverGet<Plan[]>("/platform/plans"),
    serverGet<OrgRow[]>("/platform/organizations"),
    serverGet<PaymentEvent[]>("/platform/payment-events"),
    serverGet<PlatformJnm>("/platform/jnm-stock"),
  ]);
  return (
    <>
      <PageHeader
        title="Plans & companies"
        description="Platform administration for Tanish Solar Design Cloud: the plans companies can choose, each company's plan and usage, and who can see JNM stock, and the payment messages received."
      />
      <PlatformConsole plans={plans ?? []} orgs={orgs ?? []} events={events ?? []} jnm={jnm} />
    </>
  );
}

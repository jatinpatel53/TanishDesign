import { notFound } from "next/navigation";

import PlatformConsole from "@/components/billing/PlatformConsole";
import PageHeader from "@/components/ui/PageHeader";
import { isPlatformAdmin, serverGet } from "@/lib/api";
import type { OrgRow, PaymentEvent, Plan } from "@/lib/billing";
import type { MarketSettings, MarketSummary, PlatformOrder, PlatformSupplier } from "@/lib/market";
import type { PlatformTsd } from "@/lib/tsd";
import type { ActivityPage, Overview, PlatformBooks, PlatformUser } from "@/lib/platform";

export const dynamic = "force-dynamic";
export const metadata = { title: "Platform Control Center" };

export default async function PlatformPage() {
  if (!(await isPlatformAdmin())) notFound();
  const [plans, orgs, events, tsd, overview, users, activity, suppliers, summary, settings, orders, books] = await Promise.all([
    serverGet<Plan[]>("/platform/plans"),
    serverGet<OrgRow[]>("/platform/organizations"),
    serverGet<PaymentEvent[]>("/platform/payment-events"),
    serverGet<PlatformTsd>("/platform/tsd-stock"),
    serverGet<Overview>("/platform/overview"),
    serverGet<PlatformUser[]>("/platform/users"),
    serverGet<ActivityPage>("/platform/activity?limit=50"),
    serverGet<PlatformSupplier[]>("/platform/market/suppliers?status=pending"),
    serverGet<MarketSummary>("/platform/market/summary"),
    serverGet<MarketSettings>("/platform/market/settings"),
    serverGet<PlatformOrder[]>("/platform/market/orders?limit=100"),
    serverGet<PlatformBooks>("/platform/books"),
  ]);
  return (
    <>
      <PageHeader
        title="Tanish Solar Design — Platform Control Center"
        description="Restricted controls for Tanish Solar Design's platform owner: companies, user accounts, marketplace suppliers and orders, plans and usage, TSD stock access, payments, the platform's own books, and platform-wide activity."
      />
      <PlatformConsole
        plans={plans ?? []}
        orgs={orgs ?? []}
        events={events ?? []}
        tsd={tsd}
        overview={overview}
        users={users ?? []}
        activity={activity}
        suppliers={suppliers ?? []}
        market={{ summary, settings, orders: orders ?? [] }}
        books={books}
      />
    </>
  );
}

import { notFound, redirect } from "next/navigation";

import RfqCompare from "@/components/market/RfqCompare";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { BUYER_ROLES, type BuyerRfqDetail, RFQ_LABEL, day, when } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Quote request" };

export default async function BuyerRfqPage({ params }: { params: Promise<{ id: string }> }) {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || mine.organization_kind !== "company") redirect("/app");
  const rfq = await serverGet<BuyerRfqDetail>(`/market/rfqs/${(await params).id}`).catch(() => null);
  if (!rfq) notFound();
  return (
    <div className="space-y-5">
      <PageHeader
        back={{ href: "/app/market/rfqs", label: "Quote requests" }}
        title={`RFQ-${rfq.number} · ${rfq.title}`}
        description={`${RFQ_LABEL[rfq.status]} · deliver to ${rfq.delivery_location}${rfq.needed_by ? ` by ${day(rfq.needed_by)}` : ""} · answers until ${when(rfq.closes_at)} · ${rfq.invited} suppliers invited`}
      />
      <RfqCompare rfq={rfq} canBuy={BUYER_ROLES.has(mine.role)} />
    </div>
  );
}

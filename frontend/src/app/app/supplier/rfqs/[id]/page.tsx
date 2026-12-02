import { notFound, redirect } from "next/navigation";

import ProposalForm from "@/components/market/ProposalForm";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { SELLER_ROLES, type SupplierRfqDetail, day, when } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Quote request" };

export default async function SupplierRfqPage({ params }: { params: Promise<{ id: string }> }) {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (mine?.organization_kind !== "supplier") redirect("/app");
  const rfq = await serverGet<SupplierRfqDetail>(`/market/supplier/rfqs/${(await params).id}`).catch(() => null);
  if (!rfq) notFound();
  return (
    <div className="space-y-5">
      <PageHeader
        back={{ href: "/app/supplier/rfqs", label: "Quote requests" }}
        title={`RFQ-${rfq.number} · ${rfq.title}`}
        description={`Deliver to ${rfq.delivery_location}${rfq.needed_by ? ` · needed by ${day(rfq.needed_by)}` : ""} · answer by ${when(rfq.closes_at)}`}
      />
      {rfq.note && <p className="card card-body whitespace-pre-line text-sm text-slate-700">{rfq.note}</p>}
      <ProposalForm rfq={rfq} canSell={SELLER_ROLES.has(mine.role)} />
    </div>
  );
}

import { notFound, redirect } from "next/navigation";

import BuyerOrderView from "@/components/market/BuyerOrderView";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { BUYER_ROLES, type BuyerOrder, RECEIVER_ROLES } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Marketplace order" };

export default async function BuyerOrderPage({ params }: { params: Promise<{ id: string }> }) {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || mine.organization_kind !== "company") redirect("/app");
  const order = await serverGet<BuyerOrder>(`/market/orders/${(await params).id}`).catch(() => null);
  if (!order) notFound();
  return (
    <>
      <PageHeader back={{ href: "/app/market/orders", label: "Marketplace orders" }} title={`Order MO-${order.number}`} description={`From ${order.supplier.name}`} />
      <BuyerOrderView order={order} canBuy={BUYER_ROLES.has(mine.role)} canReceive={RECEIVER_ROLES.has(mine.role)} />
    </>
  );
}

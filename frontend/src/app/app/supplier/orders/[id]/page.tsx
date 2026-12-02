import { notFound, redirect } from "next/navigation";

import SupplierOrderView from "@/components/market/SupplierOrderView";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { SELLER_ROLES, type SupplierOrder } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Order" };

export default async function SupplierOrderPage({ params }: { params: Promise<{ id: string }> }) {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (mine?.organization_kind !== "supplier") redirect("/app");
  const order = await serverGet<SupplierOrder>(`/market/supplier/orders/${(await params).id}`).catch(() => null);
  if (!order) notFound();
  return (
    <>
      <PageHeader back={{ href: "/app/supplier/orders", label: "Orders" }} title={`Order MO-${order.number}`} description={`From ${order.buyer.name}`} />
      <SupplierOrderView order={order} canSell={SELLER_ROLES.has(mine.role)} />
    </>
  );
}

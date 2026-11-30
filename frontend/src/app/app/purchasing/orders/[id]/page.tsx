import { notFound, redirect } from "next/navigation";

import OrderView from "@/components/procurement/OrderView";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { Warehouse } from "@/lib/inventory";
import { BUYER_ROLES, type PurchaseOrder, RECEIVER_ROLES } from "@/lib/procurement";

export const dynamic = "force-dynamic";
export const metadata = { title: "Purchase order" };

const UUID = /^[0-9a-f-]{36}$/i;

export default async function OrderPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/purchasing/orders/${id}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!UUID.test(id)) notFound();
  let order: PurchaseOrder | null;
  try {
    order = await serverGet<PurchaseOrder>(`/procurement/orders/${id}`);
  } catch {
    notFound();
  }
  if (!order) notFound();
  const warehouses = await serverGet<Warehouse[]>("/inventory/warehouses");
  return (
    <>
      <PageHeader
        title={`${order.code} · ${order.supplier_name}`}
        description={`Created by ${order.created_by_name}`}
        back={{ href: "/app/purchasing?tab=orders", label: "Purchase orders" }}
      />
      <OrderView order={order} warehouses={(warehouses ?? []).filter((w) => w.is_active)} canBuy={BUYER_ROLES.has(mine.role)} canReceive={RECEIVER_ROLES.has(mine.role)} />
    </>
  );
}

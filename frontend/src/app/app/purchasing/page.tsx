import { redirect } from "next/navigation";

import PurchasingBoard from "@/components/procurement/PurchasingBoard";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { StockItem, Warehouse } from "@/lib/inventory";
import { BUYER_ROLES, type OrderSummary, REQUESTER_ROLES, type RequestSummary } from "@/lib/procurement";
import type { Supplier } from "@/lib/sourcing";

export const dynamic = "force-dynamic";
export const metadata = { title: "Purchasing" };

export default async function PurchasingPage({ searchParams }: { searchParams: Promise<{ tab?: string }> }) {
  const { tab } = await searchParams;
  const me = await getMe();
  if (!me) redirect("/login?next=/app/purchasing");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const [requests, orders, items, warehouses, suppliers] = await Promise.all([
    serverGet<RequestSummary[]>("/procurement/requests"),
    serverGet<OrderSummary[]>("/procurement/orders"),
    serverGet<StockItem[]>("/inventory/items"),
    serverGet<Warehouse[]>("/inventory/warehouses"),
    serverGet<Supplier[]>("/sourcing/suppliers"),
  ]);
  return (
    <>
      <PageHeader
        title="Purchasing"
        description="Ask for stock, get it approved, compare supplier quotes, place orders and receive deliveries into your warehouses."
      />
      <PurchasingBoard
        tab={tab === "orders" ? "orders" : "requests"}
        requests={requests ?? []}
        orders={orders ?? []}
        items={items ?? []}
        warehouses={warehouses ?? []}
        suppliers={suppliers ?? []}
        canRequest={REQUESTER_ROLES.has(mine.role)}
        canBuy={BUYER_ROLES.has(mine.role)}
      />
    </>
  );
}

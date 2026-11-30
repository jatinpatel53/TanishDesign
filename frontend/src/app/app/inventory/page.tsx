import { redirect } from "next/navigation";

import InventoryBoard from "@/components/inventory/InventoryBoard";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { INVENTORY_WRITER_ROLES, type StockItem, type Warehouse } from "@/lib/inventory";

export const dynamic = "force-dynamic";
export const metadata = { title: "Inventory" };

export default async function InventoryPage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/inventory");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const [items, warehouses] = await Promise.all([
    serverGet<StockItem[]>("/inventory/items?include_inactive=true"),
    serverGet<Warehouse[]>("/inventory/warehouses"),
  ]);
  return (
    <>
      <PageHeader
        title="Inventory"
        description="Stock you hold in your own warehouses. Every change is a dated entry in the stock ledger; mistakes are corrected with a reversal, never by editing."
      />
      <InventoryBoard items={items ?? []} warehouses={warehouses ?? []} canEdit={INVENTORY_WRITER_ROLES.has(mine.role)} />
    </>
  );
}

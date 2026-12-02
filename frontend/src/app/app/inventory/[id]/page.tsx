import { notFound, redirect } from "next/navigation";

import StockItemView from "@/components/inventory/StockItemView";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { TsdStatus } from "@/lib/tsd";
import { INVENTORY_WRITER_ROLES, type MovementPage, type StockItem, type Warehouse } from "@/lib/inventory";

export const dynamic = "force-dynamic";
export const metadata = { title: "Stock item" };

const UUID = /^[0-9a-f-]{36}$/i;

export default async function StockItemPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/inventory/${id}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!UUID.test(id)) notFound();
  let item: StockItem | null;
  try {
    item = await serverGet<StockItem>(`/inventory/items/${id}`);
  } catch {
    notFound();
  }
  if (!item) notFound();
  const [warehouses, ledger, tsd] = await Promise.all([
    serverGet<Warehouse[]>("/inventory/warehouses"),
    serverGet<MovementPage>(`/inventory/movements?item_id=${id}&limit=50`),
    serverGet<TsdStatus>("/tsd-stock/status").catch(() => null),
  ]);
  return (
    <>
      <PageHeader
        title={item.name}
        description={`SKU ${item.sku}${item.product_id ? " · linked to the catalogue" : ""}`}
        back={{ href: "/app/inventory", label: "Inventory" }}
      />
      <StockItemView
        item={item}
        warehouses={(warehouses ?? []).filter((w) => w.is_active)}
        ledger={ledger ?? { items: [], next_cursor: null }}
        canEdit={INVENTORY_WRITER_ROLES.has(mine.role)}
        canShare={!!tsd?.is_source && (mine.role === "owner" || mine.role === "admin")}
      />
    </>
  );
}

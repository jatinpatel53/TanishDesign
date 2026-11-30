import { notFound, redirect } from "next/navigation";

import RequestView from "@/components/procurement/RequestView";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { Warehouse } from "@/lib/inventory";
import { APPROVER_ROLES, BUYER_ROLES, type PurchaseRequest } from "@/lib/procurement";
import type { Supplier } from "@/lib/sourcing";

export const dynamic = "force-dynamic";
export const metadata = { title: "Purchase request" };

const UUID = /^[0-9a-f-]{36}$/i;

export default async function RequestPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/purchasing/requests/${id}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!UUID.test(id)) notFound();
  let request: PurchaseRequest | null;
  try {
    request = await serverGet<PurchaseRequest>(`/procurement/requests/${id}`);
  } catch {
    notFound();
  }
  if (!request) notFound();
  const [suppliers, warehouses] = await Promise.all([serverGet<Supplier[]>("/sourcing/suppliers"), serverGet<Warehouse[]>("/inventory/warehouses")]);
  return (
    <>
      <PageHeader title={`${request.code} · ${request.title}`} description={`Raised by ${request.requested_by_name}`} back={{ href: "/app/purchasing", label: "Purchasing" }} />
      <RequestView
        request={request}
        suppliers={suppliers ?? []}
        warehouses={(warehouses ?? []).filter((w) => w.is_active)}
        isRequester={request.requested_by === me.user.id || APPROVER_ROLES.has(mine.role)}
        canApprove={APPROVER_ROLES.has(mine.role) && (request.requested_by !== me.user.id || mine.role === "owner")}
        canBuy={BUYER_ROLES.has(mine.role)}
      />
    </>
  );
}

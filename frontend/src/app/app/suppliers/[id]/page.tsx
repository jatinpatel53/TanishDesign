import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import Icon from "@/components/ui/Icon";

import SupplierDetail from "@/components/sourcing/SupplierDetail";
import { getMe, serverGet } from "@/lib/api";
import { SOURCING_WRITER_ROLES } from "@/lib/roles";
import type { OfferPage, Supplier } from "@/lib/sourcing";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function SupplierPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/suppliers/${encodeURIComponent(id)}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!UUID.test(id)) notFound();

  const supplier = await serverGet<Supplier>(`/sourcing/suppliers/${id}`).catch(() => null);
  if (!supplier) notFound();
  const offers = await serverGet<OfferPage>(`/sourcing/offers?supplier_id=${id}&limit=200`);

  return (
    <div>
      <Link href="/app/suppliers" className="mb-2 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-brand">
        <Icon name="back" className="h-4 w-4" />
        Suppliers
      </Link>
      <SupplierDetail
        supplier={supplier}
        offers={offers?.items ?? []}
        canEdit={SOURCING_WRITER_ROLES.has(mine.role) && supplier.scope === "organization"}
      />
    </div>
  );
}

import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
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
    <main className="mx-auto max-w-5xl px-6 py-10">
      <AppHeader me={me} />
      <p className="mt-8 text-sm"><Link href="/app/suppliers" className="text-brand hover:underline">← Suppliers</Link></p>
      <SupplierDetail
        supplier={supplier}
        offers={offers?.items ?? []}
        canEdit={SOURCING_WRITER_ROLES.has(mine.role) && supplier.scope === "organization"}
      />
    </main>
  );
}

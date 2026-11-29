import { redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
import SuppliersPanel from "@/components/sourcing/SuppliersPanel";
import { getMe, serverGet } from "@/lib/api";
import { SOURCING_WRITER_ROLES } from "@/lib/roles";
import type { Supplier } from "@/lib/sourcing";

export const dynamic = "force-dynamic";

export default async function SuppliersPage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/suppliers");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const suppliers = await serverGet<Supplier[]>("/sourcing/suppliers?include_inactive=true");

  return (
    <main className="mx-auto max-w-5xl px-6 py-10">
      <AppHeader me={me} />
      <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">Suppliers</h1>
        <a href="/api/v1/sourcing/offers/export.csv" className="rounded-md border border-slate-300 px-3 py-2 text-sm hover:bg-slate-50">
          Export current prices (CSV)
        </a>
      </div>
      <p className="mt-1 text-sm text-slate-500">
        Where you buy from. Prices are added per product on each catalogue page and are visible only to {mine.organization_name}.
      </p>
      {suppliers ? (
        <SuppliersPanel suppliers={suppliers} canEdit={SOURCING_WRITER_ROLES.has(mine.role)} />
      ) : (
        <p className="mt-6 text-slate-600">Suppliers could not be loaded.</p>
      )}
    </main>
  );
}

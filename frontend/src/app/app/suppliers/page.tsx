import { redirect } from "next/navigation";
import PageHeader from "@/components/ui/PageHeader";
import Icon from "@/components/ui/Icon";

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
    <div>
      <PageHeader
        title="Suppliers"
        description={`Where you buy from. Prices are added per product on each catalogue page and are visible only to ${mine.organization_name}.`}
        actions={
          <a href="/api/v1/sourcing/offers/export.csv" className="btn btn-secondary">
            <Icon name="download" className="h-4 w-4" />
            Export current prices (CSV)
          </a>
        }
      />
      {suppliers ? (
        <SuppliersPanel suppliers={suppliers} canEdit={SOURCING_WRITER_ROLES.has(mine.role)} />
      ) : (
        <p className="mt-6 text-slate-600">Suppliers could not be loaded.</p>
      )}
    </div>
  );
}

import { redirect } from "next/navigation";

import SupplierProfilePanel from "@/components/market/SupplierProfilePanel";
import PageHeader from "@/components/ui/PageHeader";
import StatCard from "@/components/ui/StatCard";
import { getMe, serverGet } from "@/lib/api";
import { type SupplierSummary, inr } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Supplier dashboard" };

export default async function SupplierDashboard() {
  const me = await getMe();
  if (!me) redirect("/login");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (mine?.organization_kind !== "supplier") redirect("/app");
  const s = await serverGet<SupplierSummary>("/market/supplier/summary");
  if (!s) redirect("/app");
  const approved = s.profile.status === "approved";
  return (
    <div className="space-y-6">
      <PageHeader
        title={mine.organization_name}
        description="Sell to solar companies on Tanish Solar Design. Buyers pay the platform first; you are paid once they confirm delivery."
      />
      {approved && (
        <section aria-label="Overview" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="New orders to accept" value={s.orders_to_accept} icon="cart" tone={s.orders_to_accept ? "sun" : "slate"} href="/app/supplier/orders?status=paid" />
          <StatCard label="Orders to ship" value={s.orders_to_ship} icon="truck" tone={s.orders_to_ship ? "sun" : "slate"} href="/app/supplier/orders?status=accepted" />
          <StatCard label="Quote requests to answer" value={s.rfqs_to_answer} icon="file" tone={s.rfqs_to_answer ? "sun" : "slate"} href="/app/supplier/rfqs" />
          <StatCard label="Products listed" value={s.active_listings} icon="tag" href="/app/supplier/listings" hint={`Paid out in 30 days: ${inr(s.paid_out_30d)}`} />
        </section>
      )}
      <SupplierProfilePanel profile={s.profile} canEdit={mine.role === "owner" || mine.role === "admin"} />
      <section className="card card-body text-sm text-slate-600">
        <h2 className="section-title">How selling works</h2>
        <ol className="mt-2 list-decimal space-y-1 pl-5">
          <li>List catalogue products with your price before GST, your GST rate and minimum order.</li>
          <li>Companies order from your list, or invite you to quote. Only you and the buyer see your quote; other suppliers never do.</li>
          <li>The buyer pays Tanish Solar Design. You see the order only once it is paid: accept it (or decline, and the buyer is refunded), then ship it.</li>
          <li>When the buyer confirms delivery, or a few days after shipping if they do not respond, your payout is sent to your bank: your price plus GST, less the GST TCS and income-tax TDS the platform must withhold by law.</li>
        </ol>
        <p className="mt-2">Tanish Solar Design charges suppliers nothing.</p>
      </section>
    </div>
  );
}

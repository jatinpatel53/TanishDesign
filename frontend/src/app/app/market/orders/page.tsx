import Link from "next/link";
import { redirect } from "next/navigation";

import { OrderBadge } from "@/components/market/OrderStatus";
import EmptyState from "@/components/ui/EmptyState";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { type BuyerOrder, day, inr } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Marketplace orders" };

export default async function BuyerOrdersPage() {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || mine.organization_kind !== "company") redirect("/app");
  const orders = (await serverGet<BuyerOrder[]>("/market/orders")) ?? [];
  return (
    <>
      <PageHeader title="Marketplace orders" description="Orders you placed with suppliers on the marketplace." />
      {orders.length === 0 ? (
        <EmptyState icon="truck" title="No marketplace orders yet" action={<Link href="/app/market" className="btn btn-primary">Browse offers</Link>}>
          Order from approved suppliers, or ask several of them for a quote.
        </EmptyState>
      ) : (
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Order</th>
                <th>Supplier</th>
                <th>Ordered</th>
                <th className="text-right">Total</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((o) => (
                <tr key={o.id}>
                  <td>
                    <Link href={`/app/market/orders/${o.id}`} className="link font-medium">MO-{o.number}</Link>
                    {o.from_rfq && <span className="block text-xs text-slate-500">From a quote request</span>}
                  </td>
                  <td>{o.supplier.name}</td>
                  <td className="tabular-nums">{day(o.timeline.created_at)}</td>
                  <td className="text-right tabular-nums">{inr(o.total)}</td>
                  <td><OrderBadge status={o.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

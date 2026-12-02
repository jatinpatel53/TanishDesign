import Link from "next/link";
import { redirect } from "next/navigation";

import { OrderBadge } from "@/components/market/OrderStatus";
import EmptyState from "@/components/ui/EmptyState";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { type SupplierOrder, day, inr } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Orders" };

const FILTERS: [string, string][] = [
  ["", "All"],
  ["paid", "To accept"],
  ["accepted", "To ship"],
  ["shipped", "Shipped"],
  ["delivered", "Payout pending"],
  ["settled", "Paid out"],
];

export default async function SupplierOrdersPage({ searchParams }: { searchParams: Promise<{ status?: string }> }) {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (mine?.organization_kind !== "supplier") redirect("/app");
  const status = (await searchParams).status ?? "";
  const orders = (await serverGet<SupplierOrder[]>(`/market/supplier/orders${status ? `?status=${encodeURIComponent(status)}` : ""}`)) ?? [];
  return (
    <>
      <PageHeader title="Orders" description="Paid orders from companies. Accept or decline each new order, then ship it." />
      <nav aria-label="Filter" className="mb-4 flex flex-wrap gap-2">
        {FILTERS.map(([k, label]) => (
          <Link key={k} href={k ? `?status=${k}` : "?"} className={`btn btn-sm ${status === k ? "btn-primary" : "btn-secondary"}`}>
            {label}
          </Link>
        ))}
      </nav>
      {orders.length === 0 ? (
        <EmptyState icon="truck" title="No orders here">Orders appear once the buyer has paid.</EmptyState>
      ) : (
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Order</th>
                <th>Buyer</th>
                <th>Ordered</th>
                <th className="text-right">Your payout</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((o) => (
                <tr key={o.id}>
                  <td>
                    <Link href={`/app/supplier/orders/${o.id}`} className="link font-medium">MO-{o.number}</Link>
                    <span className="block text-xs text-slate-500">{o.lines.length} line{o.lines.length === 1 ? "" : "s"}</span>
                  </td>
                  <td>{o.buyer.name}</td>
                  <td className="tabular-nums">{day(o.timeline.created_at)}</td>
                  <td className="text-right tabular-nums">{inr(o.payout_amount)}</td>
                  <td><OrderBadge status={o.status} side="supplier" /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

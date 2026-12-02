import Link from "next/link";
import { redirect } from "next/navigation";

import EmptyState from "@/components/ui/EmptyState";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { BUYER_ROLES, type BuyerRfq, RFQ_LABEL, badge, when } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Quote requests" };

export default async function BuyerRfqsPage() {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || mine.organization_kind !== "company") redirect("/app");
  const rfqs = (await serverGet<BuyerRfq[]>("/market/rfqs")) ?? [];
  const canBuy = BUYER_ROLES.has(mine.role);
  const action = canBuy && (
    <Link href="/app/market/rfqs/new" className="btn btn-primary">
      <Icon name="plus" className="h-4 w-4" /> New quote request
    </Link>
  );
  return (
    <>
      <PageHeader
        title="Quote requests"
        description="Ask approved suppliers to quote for a list of products. Each supplier answers privately; you compare and order the best offer."
        actions={action}
      />
      {rfqs.length === 0 ? (
        <EmptyState icon="file" title="No quote requests yet" action={action}>
          Useful for project quantities, or products no supplier lists yet.
        </EmptyState>
      ) : (
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Request</th>
                <th>Suppliers invited</th>
                <th>Proposals</th>
                <th>Closes</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {rfqs.map((r) => (
                <tr key={r.id}>
                  <td>
                    <Link href={`/app/market/rfqs/${r.id}`} className="link font-medium">RFQ-{r.number} · {r.title}</Link>
                    <span className="block text-xs text-slate-500">{r.delivery_location}</span>
                  </td>
                  <td className="tabular-nums">{r.invited}</td>
                  <td className="tabular-nums">{r.proposals_count}</td>
                  <td className="tabular-nums">{when(r.closes_at)}</td>
                  <td><span className={`${badge} bg-slate-100 text-slate-700 ring-slate-200`}>{RFQ_LABEL[r.status]}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

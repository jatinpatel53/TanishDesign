import Link from "next/link";
import { redirect } from "next/navigation";

import EmptyState from "@/components/ui/EmptyState";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { RFQ_LABEL, type SupplierRfq, badge, when } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Quote requests" };

export default async function SupplierRfqsPage({ searchParams }: { searchParams: Promise<{ state?: string }> }) {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (mine?.organization_kind !== "supplier") redirect("/app");
  const state = (await searchParams).state === "all" ? "all" : "open";
  const rfqs = (await serverGet<SupplierRfq[]>(`/market/supplier/rfqs?state=${state}`)) ?? [];
  return (
    <>
      <PageHeader
        title="Quote requests"
        description="Companies invite you to quote. Your answer is seen only by that company and Tanish Solar Design, never by other suppliers."
        actions={
          <Link href={state === "open" ? "?state=all" : "?"} className="btn btn-secondary">
            {state === "open" ? "Show all" : "Show open only"}
          </Link>
        }
      />
      {rfqs.length === 0 ? (
        <EmptyState icon="file" title={state === "open" ? "No open quote requests" : "No quote requests yet"}>
          When a company invites you to quote, it appears here.
        </EmptyState>
      ) : (
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Request</th>
                <th>Deliver to</th>
                <th>Answer by</th>
                <th>Your proposal</th>
              </tr>
            </thead>
            <tbody>
              {rfqs.map((r) => (
                <tr key={r.id}>
                  <td>
                    <Link href={`/app/supplier/rfqs/${r.id}`} className="link font-medium">
                      RFQ-{r.number} · {r.title}
                    </Link>
                    {!r.open_for_proposals && <span className={`${badge} ml-2 bg-slate-100 text-slate-600 ring-slate-200`}>{RFQ_LABEL[r.status]}</span>}
                  </td>
                  <td>{r.delivery_location}</td>
                  <td className="tabular-nums">{when(r.closes_at)}</td>
                  <td>{r.my_proposal_status ?? (r.open_for_proposals ? "Not sent yet" : "—")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

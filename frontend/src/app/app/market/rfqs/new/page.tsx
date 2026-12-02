import { redirect } from "next/navigation";

import RfqForm from "@/components/market/RfqForm";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { BUYER_ROLES, type DirectoryEntry } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "New quote request" };

export default async function NewRfqPage() {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || mine.organization_kind !== "company" || !BUYER_ROLES.has(mine.role)) redirect("/app/market/rfqs");
  const suppliers = (await serverGet<DirectoryEntry[]>("/market/suppliers")) ?? [];
  return (
    <>
      <PageHeader back={{ href: "/app/market/rfqs", label: "Quote requests" }} title="New quote request" />
      {suppliers.length === 0 ? (
        <p className="card card-body text-sm text-slate-600">No suppliers are approved on the marketplace yet. Please check back soon.</p>
      ) : (
        <RfqForm suppliers={suppliers} />
      )}
    </>
  );
}

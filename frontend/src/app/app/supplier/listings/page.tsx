import { redirect } from "next/navigation";

import ListingsManager from "@/components/market/ListingsManager";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { type Profile, SELLER_ROLES, type SupplierListing } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "My products & prices" };

export default async function SupplierListingsPage() {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (mine?.organization_kind !== "supplier") redirect("/app");
  const [listings, profile] = await Promise.all([
    serverGet<SupplierListing[]>("/market/supplier/listings"),
    serverGet<Profile>("/market/supplier/profile"),
  ]);
  return (
    <>
      <PageHeader
        title="My products & prices"
        description="Your price is private to you and Tanish Solar Design. Buyers see one final price per unit; other suppliers never see your prices."
      />
      <ListingsManager initial={listings ?? []} canSell={SELLER_ROLES.has(mine.role)} approved={profile?.status === "approved"} />
    </>
  );
}

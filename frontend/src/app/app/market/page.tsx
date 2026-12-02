import Link from "next/link";
import { redirect } from "next/navigation";

import Marketplace from "@/components/market/Marketplace";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { BUYER_ROLES, type ListingPage } from "@/lib/market";

export const dynamic = "force-dynamic";
export const metadata = { title: "Buy from suppliers" };

export default async function MarketPage() {
  const me = await getMe();
  const mine = me?.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || mine.organization_kind !== "company") redirect("/app");
  const page = (await serverGet<ListingPage>("/market/listings?limit=50")) ?? { items: [], next_offset: null };
  const canBuy = BUYER_ROLES.has(mine.role);
  return (
    <>
      <PageHeader
        title="Buy from suppliers"
        description="Offers from suppliers approved by Tanish Solar Design. Prices are per unit before GST. You pay the platform, and the supplier is paid after you confirm delivery."
        actions={
          canBuy && (
            <Link href="/app/market/rfqs/new" className="btn btn-secondary">
              <Icon name="file" className="h-4 w-4" /> Ask suppliers for a quote
            </Link>
          )
        }
      />
      <Marketplace initial={page} canBuy={canBuy} />
    </>
  );
}

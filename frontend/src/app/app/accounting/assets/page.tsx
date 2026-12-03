import AccountingTabs from "@/components/accounting/AccountingTabs";
import AssetsBoard from "@/components/accounting/AssetsBoard";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { Account, DepreciationRun, FixedAsset } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "Fixed assets · Accounting" };

export default async function AssetsPage() {
  const { status } = await requireBooks("/app/accounting/assets");
  const allowed = status.features["assets"] ?? false;
  const [assets, runs, accounts] = allowed
    ? await Promise.all([
        serverGet<FixedAsset[]>("/accounting/assets"),
        serverGet<DepreciationRun[]>("/accounting/assets/depreciation"),
        serverGet<Account[]>("/accounting/accounts"),
      ])
    : [null, null, null];
  return (
    <>
      <PageHeader
        title="Accounting"
        description="Fixed asset register and depreciation. Post the purchase as a bill, expense or journal to a fixed-asset account, then add the asset here."
      />
      <AccountingTabs />
      {allowed ? (
        <AssetsBoard assets={assets ?? []} runs={runs ?? []} accounts={accounts ?? []} />
      ) : (
        <p className="card card-body text-sm text-slate-600">The fixed asset register is part of Advanced accounting. Upgrade your plan to use it.</p>
      )}
    </>
  );
}

import AccountingTabs from "@/components/accounting/AccountingTabs";
import BankBoard from "@/components/accounting/BankBoard";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { Account, BankAccountRow, BankReconciliation } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "Bank reconciliation · Accounting" };

type Search = { account?: string; as_of?: string; show?: string };

export default async function BankPage({ searchParams }: { searchParams: Promise<Search> }) {
  const { status } = await requireBooks("/app/accounting/bank");
  const sp = await searchParams;
  const allowed = status.features["bank.reconcile"] ?? false;
  const banks = allowed ? ((await serverGet<BankAccountRow[]>("/accounting/bank/accounts")) ?? []) : [];
  const current = banks.find((b) => b.id === sp.account) ?? banks[0];
  const show = sp.show === "all" ? "all" : "open";
  const q = new URLSearchParams({ show });
  if (sp.as_of && /^\d{4}-\d{2}-\d{2}$/.test(sp.as_of)) q.set("as_of", sp.as_of);
  const [rec, accounts] = current
    ? await Promise.all([serverGet<BankReconciliation>(`/accounting/bank/${current.id}?${q}`), serverGet<Account[]>("/accounting/accounts")])
    : [null, null];
  return (
    <>
      <PageHeader title="Accounting" description="Import your bank's CSV statement, match it to the books, and see what explains any difference." />
      <AccountingTabs />
      {!allowed ? (
        <p className="card card-body text-sm text-slate-600">Bank reconciliation is part of Advanced accounting. Upgrade your plan to use it.</p>
      ) : !current ? (
        <p className="card card-body text-sm text-slate-600">Add a bank account to your chart of accounts first.</p>
      ) : (
        <BankBoard key={`${current.id}-${show}-${rec?.as_of}`} banks={banks} current={current} rec={rec} accounts={accounts ?? []} show={show} />
      )}
    </>
  );
}

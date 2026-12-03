import Link from "next/link";
import { redirect } from "next/navigation";

import AccountingBoard from "@/components/accounting/AccountingBoard";
import AccountingTabs from "@/components/accounting/AccountingTabs";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { type Account, type AccountingStatus, type LedgerView, type PartyBalance, TIER_LABEL, moneyAlways } from "@/lib/accounting";
import { MANAGER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";
export const metadata = { title: "Accounting" };

const sum = (rows: PartyBalance[], pick: (r: PartyBalance) => string) => rows.reduce((s, r) => s + Math.max(Number(pick(r)), 0), 0);

export default async function AccountingPage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/accounting");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || !MANAGER_ROLES.has(mine.role)) redirect("/app");
  const status = await serverGet<AccountingStatus>("/accounting/status");
  if (!status) redirect("/app");
  if (status.tier === "none" || !status.set_up) {
    return (
      <>
        <PageHeader title="Accounting" description="Your company's books: GST invoices, receipts, bills, expenses and reports, all on one double-entry ledger." />
        <AccountingBoard status={status} settings={null} accounts={[]} journals={[]} />
      </>
    );
  }
  const [customers, suppliers, accounts] = await Promise.all([
    serverGet<PartyBalance[]>("/accounting/customers/balances"),
    serverGet<PartyBalance[]>("/accounting/suppliers/balances"),
    serverGet<Account[]>("/accounting/accounts"),
  ]);
  const money = (accounts ?? []).filter((a) => a.kind === "bank" || a.kind === "cash");
  const books = await Promise.all(money.map((a) => serverGet<LedgerView>(`/accounting/cash-book/${a.id}`)));
  const recv = sum(customers ?? [], (r) => r.balance);
  const overdue = (customers ?? []).reduce((s, r) => s + Number(r.ageing["1_30"]) + Number(r.ageing["31_60"]) + Number(r.ageing["61_90"]) + Number(r.ageing.over_90), 0);
  const pay = sum(suppliers ?? [], (r) => r.balance);
  const cards: [string, number, string][] = [
    ["Customers owe you", recv, "/app/accounting/reports"],
    ["Overdue from customers", overdue, "/app/accounting/reports"],
    ["You owe suppliers", pay, "/app/accounting/reports?tab=suppliers"],
  ];
  return (
    <>
      <PageHeader
        title="Accounting"
        description="Your company's books: GST invoices, receipts, bills, expenses and reports, all on one double-entry ledger."
        actions={
          <>
            <span className="rounded-full bg-brand-soft px-3 py-1 text-xs font-semibold text-brand-dark">{TIER_LABEL[status.tier]}</span>
            <Link href="/app/accounting/invoices?new=1" className="btn btn-primary">
              New invoice
            </Link>
          </>
        }
      />
      <AccountingTabs />
      <div className="grid gap-4 sm:grid-cols-3">
        {cards.map(([label, v, href]) => (
          <Link key={label} href={href} className="card card-body hover:border-brand">
            <p className="text-sm text-slate-500">{label}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">₹ {moneyAlways(v)}</p>
          </Link>
        ))}
      </div>
      <h2 className="section-title mt-8 mb-3">Bank and cash</h2>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {money.map((a, i) => (
          <Link key={a.id} href={`/app/accounting/reports?tab=cash&account=${a.id}`} className="card card-body hover:border-brand">
            <p className="text-sm text-slate-500">
              {a.name} <span className="font-mono text-xs">{a.code}</span>
            </p>
            <p className="mt-1 text-xl font-semibold tabular-nums text-slate-900">₹ {moneyAlways(books[i]?.closing ?? 0)}</p>
          </Link>
        ))}
      </div>
    </>
  );
}

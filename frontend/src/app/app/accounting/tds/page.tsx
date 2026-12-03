import AccountingTabs from "@/components/accounting/AccountingTabs";
import TdsBoard from "@/components/accounting/TdsBoard";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { Account, Bill, Invoice, TdsRegister, TdsSection } from "@/lib/accounting";
import { fyStart } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "TDS · Accounting" };

export default async function TdsPage({ searchParams }: { searchParams: Promise<{ fy?: string }> }) {
  const { status } = await requireBooks("/app/accounting/tds");
  const sp = await searchParams;
  const start = Number(fyStart().slice(0, 4));
  const fy = sp.fy && /^\d{4}-\d{2}$/.test(sp.fy) ? sp.fy : `${start}-${String((start + 1) % 100).padStart(2, "0")}`;
  const allowed = status.features["tds"] ?? false;
  const [reg, sections, bills, invoices, accounts] = allowed
    ? await Promise.all([
        serverGet<TdsRegister>(`/accounting/tds/register?fy=${fy}`),
        serverGet<TdsSection[]>("/accounting/tds/sections"),
        serverGet<Bill[]>("/accounting/bills?limit=200"),
        serverGet<Invoice[]>("/accounting/invoices?limit=200"),
        serverGet<Account[]>("/accounting/accounts"),
      ])
    : [null, null, null, null, null];
  return (
    <>
      <PageHeader title="Accounting" description="Tax deducted at source: deduct on supplier bills, deposit each month, and track TDS your customers deducted." />
      <AccountingTabs />
      {allowed && reg ? (
        <TdsBoard
          key={fy}
          fy={fy}
          reg={reg}
          sections={sections ?? []}
          bills={(bills ?? []).filter((b) => b.status === "posted" && Number(b.balance) > 0)}
          invoices={(invoices ?? []).filter((i) => i.status === "issued" && Number(i.balance) > 0)}
          banks={(accounts ?? []).filter((a) => a.kind === "bank" && a.is_active)}
        />
      ) : (
        <p className="card card-body text-sm text-slate-600">TDS is part of Advanced accounting. Upgrade your plan to use it.</p>
      )}
    </>
  );
}

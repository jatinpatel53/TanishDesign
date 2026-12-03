import AccountingTabs from "@/components/accounting/AccountingTabs";
import MoneyBoard from "@/components/accounting/MoneyBoard";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { Account, Settlement } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "Receipts and payments" };

type Named = { id: string; name: string };

export default async function MoneyPage() {
  await requireBooks("/app/accounting/money");
  const [settlements, customers, suppliers, accounts] = await Promise.all([
    serverGet<Settlement[]>("/accounting/settlements?limit=200"),
    serverGet<{ items: Named[] }>("/customers?limit=100"),
    serverGet<Named[]>("/sourcing/suppliers"),
    serverGet<Account[]>("/accounting/accounts"),
  ]);
  return (
    <>
      <PageHeader title="Receipts and payments" description="Money in from customers and money out to suppliers. Each one is set against the oldest open invoices or bills unless you pick them." />
      <AccountingTabs />
      <MoneyBoard
        settlements={settlements ?? []}
        customers={(customers?.items ?? []).map((c) => ({ id: c.id, name: c.name }))}
        suppliers={(suppliers ?? []).map((s) => ({ id: s.id, name: s.name }))}
        accounts={(accounts ?? []).filter((a) => a.is_active && (a.kind === "bank" || a.kind === "cash"))}
      />
    </>
  );
}

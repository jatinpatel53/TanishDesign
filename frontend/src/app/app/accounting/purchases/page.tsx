import AccountingTabs from "@/components/accounting/AccountingTabs";
import PurchasesBoard from "@/components/accounting/PurchasesBoard";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { Account, AccountingSettings, AdjustmentNote, Bill, Expense } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "Bills and expenses" };

type Named = { id: string; name: string };

export default async function PurchasesPage() {
  const { status } = await requireBooks("/app/accounting/purchases");
  const canNotes = !!status.features.notes;
  const [bills, expenses, suppliers, accounts, settings, notes] = await Promise.all([
    serverGet<Bill[]>("/accounting/bills?limit=200"),
    serverGet<Expense[]>("/accounting/expenses?limit=200"),
    serverGet<Named[]>("/sourcing/suppliers"),
    serverGet<Account[]>("/accounting/accounts"),
    serverGet<AccountingSettings>("/accounting/settings"),
    canNotes ? serverGet<AdjustmentNote[]>("/accounting/notes?kind=debit&limit=200") : Promise.resolve([]),
  ]);
  const active = (accounts ?? []).filter((a) => a.is_active);
  return (
    <>
      <PageHeader title="Bills and expenses" description="Supplier bills go to what you owe suppliers; expenses are paid on the spot from bank or cash. GST input credit is claimed only when you are GST registered and the vendor's GSTIN is given." />
      <AccountingTabs />
      <PurchasesBoard
        bills={bills ?? []}
        expenses={expenses ?? []}
        suppliers={(suppliers ?? []).map((s) => ({ id: s.id, name: s.name }))}
        costAccounts={active.filter((a) => (a.type === "expense" && a.kind === "general") || (a.type === "asset" && (a.kind === "general" || a.kind === "stock")))}
        moneyAccounts={active.filter((a) => a.kind === "bank" || a.kind === "cash")}
        gstFree={settings?.gst_registration !== "regular"}
        notes={notes ?? []}
        canNotes={canNotes}
      />
    </>
  );
}

import { notFound } from "next/navigation";

import AccountingTabs from "@/components/accounting/AccountingTabs";
import InvoiceView from "@/components/accounting/InvoiceView";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { Account, AdjustmentNote, Invoice, Settlement } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "Invoice" };

export default async function InvoicePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { status } = await requireBooks(`/app/accounting/invoices/${id}`);
  const canNotes = !!status.features.notes;
  const inv = await serverGet<Invoice>(`/accounting/invoices/${id}`);
  if (!inv) notFound();
  const [accounts, receipts, notes] = await Promise.all([
    serverGet<Account[]>("/accounting/accounts"),
    serverGet<Settlement[]>(`/accounting/settlements?direction=in&party_id=${inv.customer_id}&limit=200`),
    canNotes ? serverGet<AdjustmentNote[]>(`/accounting/notes?document_id=${inv.id}`) : Promise.resolve([]),
  ]);
  const mine = (receipts ?? []).filter((r) => r.status === "posted" && r.allocations.some((a) => a.document_id === inv.id));
  return (
    <>
      <PageHeader title={inv.number ?? "Draft invoice"} description={`${inv.kind === "tax_invoice" ? "Tax invoice" : "Bill of supply"} for ${inv.customer_name}`} />
      <AccountingTabs />
      <InvoiceView key={`${inv.status}-${inv.paid}-${inv.credited}`} initial={inv} moneyAccounts={(accounts ?? []).filter((a) => a.kind === "bank" || a.kind === "cash")} receipts={mine} notes={notes ?? []} canNotes={canNotes} />
    </>
  );
}

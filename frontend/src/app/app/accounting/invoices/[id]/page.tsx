import { notFound } from "next/navigation";

import AccountingTabs from "@/components/accounting/AccountingTabs";
import InvoiceView from "@/components/accounting/InvoiceView";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { Account, Invoice, Settlement } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "Invoice" };

export default async function InvoicePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireBooks(`/app/accounting/invoices/${id}`);
  const inv = await serverGet<Invoice>(`/accounting/invoices/${id}`);
  if (!inv) notFound();
  const [accounts, receipts] = await Promise.all([
    serverGet<Account[]>("/accounting/accounts"),
    serverGet<Settlement[]>(`/accounting/settlements?direction=in&party_id=${inv.customer_id}&limit=200`),
  ]);
  const mine = (receipts ?? []).filter((r) => r.status === "posted" && r.allocations.some((a) => a.document_id === inv.id));
  return (
    <>
      <PageHeader title={inv.number ?? "Draft invoice"} description={`${inv.kind === "tax_invoice" ? "Tax invoice" : "Bill of supply"} for ${inv.customer_name}`} />
      <AccountingTabs />
      <InvoiceView initial={inv} moneyAccounts={(accounts ?? []).filter((a) => a.kind === "bank" || a.kind === "cash")} receipts={mine} />
    </>
  );
}

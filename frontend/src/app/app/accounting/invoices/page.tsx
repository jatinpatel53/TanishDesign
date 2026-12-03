import AccountingTabs from "@/components/accounting/AccountingTabs";
import InvoicesBoard from "@/components/accounting/InvoicesBoard";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { AccountingSettings, Invoice } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "Invoices" };

type Named = { id: string; name: string };

export default async function InvoicesPage({ searchParams }: { searchParams: Promise<{ new?: string }> }) {
  await requireBooks("/app/accounting/invoices");
  const sp = await searchParams;
  const [invoices, customers, projects, settings] = await Promise.all([
    serverGet<Invoice[]>("/accounting/invoices?limit=200"),
    serverGet<{ items: Named[] }>("/customers?limit=100"),
    serverGet<{ items: (Named & { customer_id: string })[] }>("/projects?state=all&limit=100"),
    serverGet<AccountingSettings>("/accounting/settings"),
  ]);
  return (
    <>
      <PageHeader title="Invoices" description="GST tax invoices and bills of supply. Drafts can be changed; an issued invoice is posted to the books and can only be cancelled." />
      <AccountingTabs />
      <InvoicesBoard
        invoices={invoices ?? []}
        customers={(customers?.items ?? []).map((c) => ({ id: c.id, name: c.name }))}
        projects={(projects?.items ?? []).map((p) => ({ id: p.id, name: p.name, customer_id: p.customer_id }))}
        gstFree={settings?.gst_registration !== "regular"}
        startNew={sp.new === "1"}
      />
    </>
  );
}

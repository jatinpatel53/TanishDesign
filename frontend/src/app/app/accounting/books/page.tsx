import AccountingBoard from "@/components/accounting/AccountingBoard";
import AccountingTabs from "@/components/accounting/AccountingTabs";
import TallyExport from "@/components/accounting/TallyExport";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { Account, AccountingSettings, Journal } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "Books · Accounting" };

export default async function BooksPage() {
  const { status } = await requireBooks("/app/accounting/books");
  const [settings, accounts, journals] = await Promise.all([
    serverGet<AccountingSettings>("/accounting/settings"),
    serverGet<Account[]>("/accounting/accounts?include_inactive=true"),
    serverGet<Journal[]>("/accounting/journals?limit=100"),
  ]);
  return (
    <>
      <PageHeader title="Accounting" description="Journal, chart of accounts, trial balance and settings. Posted entries are never edited, only reversed." />
      <AccountingTabs />
      <AccountingBoard status={status} settings={settings} accounts={accounts ?? []} journals={journals ?? []} />
      {status.features["tally.export"] && settings && (
        <div className="mt-5">
          <TallyExport booksStart={settings.books_start} />
        </div>
      )}
    </>
  );
}

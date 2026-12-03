import { redirect } from "next/navigation";

import AccountingBoard from "@/components/accounting/AccountingBoard";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { Account, AccountingSettings, AccountingStatus, Journal } from "@/lib/accounting";
import { MANAGER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";
export const metadata = { title: "Accounting" };

export default async function AccountingPage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/accounting");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || !MANAGER_ROLES.has(mine.role)) redirect("/app");
  const status = await serverGet<AccountingStatus>("/accounting/status");
  if (!status) redirect("/app");
  const ready = status.set_up && status.tier !== "none";
  const [settings, accounts, journals] = ready
    ? await Promise.all([
        serverGet<AccountingSettings>("/accounting/settings"),
        serverGet<Account[]>("/accounting/accounts?include_inactive=true"),
        serverGet<Journal[]>("/accounting/journals?limit=100"),
      ])
    : [null, null, null];
  return (
    <>
      <PageHeader
        title="Accounting"
        description="Your company's books. Every entry is double-entry and balanced; posted entries are never edited, only reversed."
      />
      <AccountingBoard status={status} settings={settings} accounts={accounts ?? []} journals={journals ?? []} />
    </>
  );
}

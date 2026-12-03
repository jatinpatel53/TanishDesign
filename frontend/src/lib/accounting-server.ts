import { redirect } from "next/navigation";

import { getMe, serverGet } from "@/lib/api";
import type { AccountingStatus } from "@/lib/accounting";
import { MANAGER_ROLES } from "@/lib/roles";

/** Signed-in owner or admin with books set up on a plan that includes accounting; else redirect
 *  to the accounting home, which explains what is missing. */
export async function requireBooks(next: string): Promise<{ status: AccountingStatus; role: string }> {
  const me = await getMe();
  if (!me) redirect(`/login?next=${next}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || !MANAGER_ROLES.has(mine.role)) redirect("/app");
  const status = await serverGet<AccountingStatus>("/accounting/status");
  if (!status || status.tier === "none" || !status.set_up) redirect("/app/accounting");
  return { status, role: mine.role };
}

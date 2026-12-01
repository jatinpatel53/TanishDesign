import { redirect } from "next/navigation";

import AppShell from "@/components/AppShell";
import { getMe, isPlatformAdmin, serverGet } from "@/lib/api";
import type { JnmStatus } from "@/lib/jnm";

async function jnmAvailable(): Promise<boolean> {
  try {
    return (await serverGet<JnmStatus>("/jnm-stock/status"))?.available ?? false;
  } catch {
    return false; // the menu entry is a convenience; never break the app shell over it
  }
}

export const dynamic = "force-dynamic";

export default async function SignedInLayout({ children }: { children: React.ReactNode }) {
  const me = await getMe();
  if (!me) redirect("/login");
  return (
    <AppShell me={me} platformAdmin={await isPlatformAdmin()} jnmStock={await jnmAvailable()}>
      {children}
    </AppShell>
  );
}

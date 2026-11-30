import { redirect } from "next/navigation";

import AppShell from "@/components/AppShell";
import { getMe, isPlatformAdmin } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function SignedInLayout({ children }: { children: React.ReactNode }) {
  const me = await getMe();
  if (!me) redirect("/login");
  return (
    <AppShell me={me} platformAdmin={await isPlatformAdmin()}>
      {children}
    </AppShell>
  );
}

import { redirect } from "next/navigation";

import AppShell from "@/components/AppShell";
import { getMe } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function SignedInLayout({ children }: { children: React.ReactNode }) {
  const me = await getMe(); // one API call: the user, their companies and the menu flags
  if (!me) redirect("/login");
  const support = { email: process.env.SUPPORT_EMAIL || null, phone: process.env.SUPPORT_PHONE || null };
  return (
    <AppShell me={me} platformAdmin={me.platform_admin} tsdStock={me.tsd_stock} support={support}>
      {children}
    </AppShell>
  );
}

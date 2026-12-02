import { headers } from "next/headers";
import { redirect } from "next/navigation";

import CaptureSettings from "@/components/leads/CaptureSettings";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, type Member, serverGet } from "@/lib/api";
import type { Capture } from "@/lib/leads";
import { MANAGER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function CapturePage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/leads/capture");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const [cap, members] = await Promise.all([serverGet<Capture>("/leads/capture"), serverGet<Member[]>("/organization/members")]);
  if (!cap) redirect("/app/leads");
  const h = await headers();
  const host = h.get("x-forwarded-host") ?? h.get("host") ?? "localhost:3000";
  const proto = h.get("x-forwarded-proto") ?? (host.startsWith("localhost") ? "http" : "https");
  return (
    <div className="max-w-4xl">
      <PageHeader
        back={{ href: "/app/leads", label: "Leads" }}
        title="Website enquiry form"
        description="A simple form people fill in from your website, social pages or a QR code. Every enquiry arrives here as a lead."
      />
      <CaptureSettings initial={cap} members={members ?? []} origin={`${proto}://${host}`} canManage={MANAGER_ROLES.has(mine.role)} />
    </div>
  );
}
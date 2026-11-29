import { notFound, redirect } from "next/navigation";

import SiteForm from "@/components/crm/SiteForm";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { Customer } from "@/lib/crm";
import { CRM_WRITER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function NewSitePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/customers/${id}/sites/new`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || !CRM_WRITER_ROLES.has(mine.role)) redirect(`/app/customers/${id}`);
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const customer = await serverGet<Customer>(`/customers/${id}`);
  if (!customer) notFound();
  if (customer.status !== "active") redirect(`/app/customers/${id}`);

  return (
    <div className="max-w-4xl">
      <PageHeader
        back={{ href: `/app/customers/${id}`, label: customer.name }}
        title="Add site"
        description="Only the name is required. Fill in the rest during or after the site survey."
      />
      <SiteForm customerId={customer.id} customerName={customer.name} />
    </div>
  );
}

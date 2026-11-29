import { notFound, redirect } from "next/navigation";

import CustomerDetail from "@/components/crm/CustomerDetail";
import { getMe, serverGet } from "@/lib/api";
import type { Customer } from "@/lib/crm";
import { CRM_WRITER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function CustomerPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/customers/${id}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const customer = await serverGet<Customer>(`/customers/${id}`);
  if (!customer) notFound();
  return <CustomerDetail key={customer.id} initial={customer} canEdit={CRM_WRITER_ROLES.has(mine.role)} />;
}

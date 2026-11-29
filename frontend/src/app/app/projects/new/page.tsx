import { redirect } from "next/navigation";

import ProjectWizard from "@/components/projects/ProjectWizard";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { Customer, CustomerSummary, Site } from "@/lib/crm";
import { CRM_WRITER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f-]{36}$/i;

function summary(c: Customer): CustomerSummary {
  const primary = c.contacts.find((k) => k.is_primary);
  return {
    id: c.id,
    name: c.name,
    customer_type: c.customer_type,
    email: c.email,
    phone: c.phone,
    city: c.city,
    region: c.region,
    status: c.status,
    primary_contact: primary ? primary.name : null,
    created_at: c.created_at,
  };
}

export default async function NewProjectPage({ searchParams }: { searchParams: Promise<{ customer_id?: string; site_id?: string }> }) {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/projects/new");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || !CRM_WRITER_ROLES.has(mine.role)) redirect("/app/projects");
  const sp = await searchParams;
  let site: Site | null = null;
  if (sp.site_id && UUID.test(sp.site_id)) {
    site = await serverGet<Site>(`/sites/${sp.site_id}`);
    if (site?.status !== "active") site = null;
  }
  const cid = site?.customer_id ?? (sp.customer_id && UUID.test(sp.customer_id) ? sp.customer_id : null);
  const customer = cid ? await serverGet<Customer>(`/customers/${cid}`) : null;
  const active = customer && customer.status === "active" ? summary(customer) : null;

  return (
    <div>
      <PageHeader back={{ href: "/app/projects", label: "Projects" }} title="Start a project" description="Four quick steps. You can change everything later." />
      <ProjectWizard customer={active} site={active ? site : null} />
    </div>
  );
}

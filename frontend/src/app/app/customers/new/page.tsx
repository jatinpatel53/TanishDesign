import { redirect } from "next/navigation";

import CustomerForm from "@/components/crm/CustomerForm";
import PageHeader from "@/components/ui/PageHeader";
import { getMe } from "@/lib/api";
import { CRM_WRITER_ROLES } from "@/lib/roles";

export default async function NewCustomerPage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/customers/new");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine || !CRM_WRITER_ROLES.has(mine.role)) redirect("/app/customers");

  return (
    <div className="max-w-4xl">
      <PageHeader
        back={{ href: "/app/customers", label: "All customers" }}
        title="Add customer"
        description="Only the name is required. Everything else can be filled in later."
      />
      <CustomerForm />
    </div>
  );
}

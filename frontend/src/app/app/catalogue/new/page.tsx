import { redirect } from "next/navigation";
import PageHeader from "@/components/ui/PageHeader";

import NewProductForm from "@/components/catalogue/NewProductForm";
import { getMe, serverGet } from "@/lib/api";
import type { Category, Manufacturer } from "@/lib/catalogue";
import { CATALOGUE_EDITOR_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function NewProductPage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/catalogue/new");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const canEdit = CATALOGUE_EDITOR_ROLES.has(mine.role);

  const [categories, manufacturers] = canEdit
    ? await Promise.all([
        serverGet<Category[]>("/catalogue/categories"),
        serverGet<Manufacturer[]>("/catalogue/manufacturers"),
      ])
    : [null, null];

  return (
    <div>
      <PageHeader
        back={{ href: "/app/catalogue", label: "Products" }}
        title="Add product"
        description="Start with what identifies the product. You fill in the specification on the next screen."
      />
      {canEdit && categories && manufacturers ? (
        <>
          <NewProductForm categories={categories} manufacturers={manufacturers} />
        </>
      ) : (
        <p className="mt-6 text-slate-600">Only owners, admins and catalogue editors can add products.</p>
      )}
    </div>
  );
}

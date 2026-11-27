import Link from "next/link";
import { redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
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
    <main className="mx-auto max-w-3xl px-6 py-10">
      <AppHeader me={me} />
      <p className="mt-8 text-sm"><Link href="/app/catalogue" className="text-brand hover:underline">← Catalogue</Link></p>
      <h1 className="mt-2 text-2xl font-semibold">Add product</h1>
      {canEdit && categories && manufacturers ? (
        <>
          <p className="mt-1 text-sm text-slate-500">
            Start with what identifies the product. You fill in the specification on the next screen.
          </p>
          <NewProductForm categories={categories} manufacturers={manufacturers} />
        </>
      ) : (
        <p className="mt-6 text-slate-600">Only owners, admins and catalogue editors can add products.</p>
      )}
    </main>
  );
}

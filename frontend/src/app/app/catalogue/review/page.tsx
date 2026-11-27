import Link from "next/link";
import { redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
import { getMe, serverGet, type Member } from "@/lib/api";
import { productTitle, type ReviewItem } from "@/lib/catalogue";
import { CATALOGUE_APPROVER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function ReviewQueuePage() {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/catalogue/review");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const canReview = CATALOGUE_APPROVER_ROLES.has(mine.role);
  const [items, members] = canReview
    ? await Promise.all([serverGet<ReviewItem[]>("/catalogue/review-queue"), serverGet<Member[]>("/organization/members")])
    : [null, null];
  const names: Record<string, string> = Object.fromEntries((members ?? []).map((m) => [m.user_id, m.full_name]));

  return (
    <main className="mx-auto max-w-3xl px-6 py-10">
      <AppHeader me={me} />
      <h1 className="mt-8 text-2xl font-semibold">Specifications to review</h1>
      <p className="mt-1 text-sm text-slate-500">Oldest first. You can&apos;t approve a version you created, edited or sent for review.</p>
      {!canReview ? (
        <p className="mt-6 text-slate-600">Only owners, admins and catalogue approvers can review specifications.</p>
      ) : !items || items.length === 0 ? (
        <p className="mt-6 text-slate-600">Nothing is waiting for review.</p>
      ) : (
        <ul className="mt-6 divide-y divide-slate-200 rounded-lg border border-slate-200">
          {items.map(({ product, version }) => {
            const mineToo = [version.created_by, version.last_edited_by, version.submitted_by].includes(me.user.id);
            return (
              <li key={version.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                <div>
                  <Link href={`/app/catalogue/${product.id}`} className="font-medium text-brand hover:underline">
                    {productTitle(product)}
                  </Link>
                  <p className="text-sm text-slate-500">
                    {product.category_name} · version {version.version_number} · sent by{" "}
                    {version.submitted_by === me.user.id ? "you" : names[version.submitted_by ?? ""] ?? "a former member"}
                    {version.submitted_at && ` on ${new Date(version.submitted_at).toLocaleDateString(undefined, { dateStyle: "medium" })}`}
                  </p>
                </div>
                {mineToo && <span className="text-xs text-slate-500">Needs another approver</span>}
              </li>
            );
          })}
        </ul>
      )}
    </main>
  );
}

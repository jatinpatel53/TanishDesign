import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
import DatasheetLink from "@/components/catalogue/DatasheetLink";
import NewVersionButton from "@/components/catalogue/NewVersionButton";
import ProductIdentity from "@/components/catalogue/ProductIdentity";
import ReviewActions from "@/components/catalogue/ReviewActions";
import SpecTable from "@/components/catalogue/SpecTable";
import StatusBadge from "@/components/catalogue/StatusBadge";
import VersionEditor from "@/components/catalogue/VersionEditor";
import VersionHistory from "@/components/catalogue/VersionHistory";
import OffersPanel from "@/components/sourcing/OffersPanel";
import { getMe, serverGet, type Member } from "@/lib/api";
import type { Category, Manufacturer, ProductDetail } from "@/lib/catalogue";
import { LIFECYCLE_LABEL, productTitle } from "@/lib/catalogue";
import { CATALOGUE_APPROVER_ROLES, CATALOGUE_EDITOR_ROLES, SOURCING_WRITER_ROLES } from "@/lib/roles";
import type { OfferPage, Supplier } from "@/lib/sourcing";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function ProductPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/catalogue/${encodeURIComponent(id)}`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!UUID.test(id)) notFound();

  const product = await serverGet<ProductDetail>(`/catalogue/products/${id}`).catch(() => null);
  if (!product) notFound();
  const canSource = SOURCING_WRITER_ROLES.has(mine.role);
  const [categories, members, manufacturers, currentOffers, scheduled, suppliers] = await Promise.all([
    serverGet<Category[]>("/catalogue/categories"),
    serverGet<Member[]>("/organization/members"),
    serverGet<Manufacturer[]>("/catalogue/manufacturers"),
    serverGet<OfferPage>(`/sourcing/offers?product_id=${id}&state=current&limit=200`),
    serverGet<OfferPage>(`/sourcing/offers?product_id=${id}&state=scheduled&limit=200`),
    canSource ? serverGet<Supplier[]>("/sourcing/suppliers") : Promise.resolve([] as Supplier[]),
  ]);
  const offers = [...(currentOffers?.items ?? []), ...(scheduled?.items ?? [])];

  const fields = categories?.find((c) => c.code === product.category_code)?.fields ?? [];
  const names: Record<string, string> = Object.fromEntries((members ?? []).map((m) => [m.user_id, m.full_name]));
  names[me.user.id] = "you";

  const own = product.scope === "organization";
  const canEdit = own && CATALOGUE_EDITOR_ROLES.has(mine.role);
  const canApprove = own && CATALOGUE_APPROVER_ROLES.has(mine.role);
  const current = product.versions.find((v) => v.status === "approved") ?? null;
  const open = product.versions.find((v) => v.status === "draft" || v.status === "in_review") ?? null;
  const locked = product.versions.some((v) => v.status === "approved" || v.status === "retired");
  const involved = open ? [open.created_by, open.last_edited_by, open.submitted_by].includes(me.user.id) : false;

  return (
    <main className="mx-auto max-w-5xl px-6 py-10">
      <AppHeader me={me} />
      <p className="mt-8 text-sm"><Link href="/app/catalogue" className="text-brand hover:underline">← Catalogue</Link></p>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold">{productTitle(product)}</h1>
        {product.scope === "global" && <span className="rounded bg-sky-100 px-1.5 py-0.5 text-xs text-sky-800">Global, read only</span>}
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700">
          {LIFECYCLE_LABEL[product.lifecycle_status] ?? product.lifecycle_status}
        </span>
      </div>
      <p className="mt-1 text-sm text-slate-500">{product.category_name}</p>

      <ProductIdentity product={product} manufacturers={manufacturers ?? []} canEdit={canEdit} locked={locked} />

      <section className="mt-10">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">
            Approved specification {current && <span className="text-slate-500">(version {current.version_number})</span>}
          </h2>
          {canEdit && !open && <NewVersionButton productId={product.id} hasApproved={current !== null} />}
        </div>
        {current ? (
          <>
            <SpecTable fields={fields} spec={current.specification} />
            <p className="mt-3 text-sm text-slate-600">
              Source: {current.source_reference ?? "not recorded"}
              {current.datasheet_file_id && (
                <> · <DatasheetLink fileId={current.datasheet_file_id} /></>
              )}
            </p>
          </>
        ) : (
          <p className="mt-3 text-slate-600">No version has been approved yet, so this product cannot be used in designs.</p>
        )}
      </section>

      {open && (
        <section className="mt-10 rounded-lg border border-slate-200 p-5">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-lg font-semibold">Version {open.version_number}</h2>
            <StatusBadge status={open.status} />
          </div>
          {open.review_note && open.status === "draft" && (
            <p className="mt-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">
              Returned by the reviewer: {open.review_note}
            </p>
          )}
          {open.status === "draft" && canEdit ? (
            <VersionEditor key={open.id} productId={product.id} version={open} fields={fields} />
          ) : (
            <>
              <SpecTable fields={fields} spec={open.specification} />
              <p className="mt-3 text-sm text-slate-600">
                Source: {open.source_reference ?? "not recorded"}
                {open.datasheet_file_id && (
                  <> · <DatasheetLink fileId={open.datasheet_file_id} /></>
                )}
              </p>
              {open.status === "draft" && (
                <p className="mt-3 text-sm text-slate-500">A catalogue editor is still working on this version.</p>
              )}
            </>
          )}
          {open.status === "in_review" && canApprove && (
            <ReviewActions productId={product.id} versionId={open.id} blocked={involved} />
          )}
          {open.status === "in_review" && !canApprove && (
            <p className="mt-4 text-sm text-slate-500">Waiting for an owner, admin or catalogue approver to review it.</p>
          )}
        </section>
      )}

      <OffersPanel productId={product.id} offers={offers} suppliers={suppliers ?? []} canEdit={canSource} />

      <VersionHistory versions={product.versions} names={names} />
    </main>
  );
}

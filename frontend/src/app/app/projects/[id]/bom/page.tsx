import { notFound, redirect } from "next/navigation";

import BomEditor from "@/components/boms/BomEditor";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import type { Bom, BomSummary, DocumentRow } from "@/lib/boms";
import type { AccountingStatus } from "@/lib/accounting";
import type { Project } from "@/lib/projects";
import { CRM_WRITER_ROLES, MANAGER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";
export const metadata = { title: "Bill of materials" };

const UUID = /^[0-9a-f-]{36}$/i;

export default async function BomPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<{ revision?: string; bom?: string }> }) {
  const { id } = await params;
  const { revision, bom } = await searchParams;
  const me = await getMe();
  if (!me) redirect(`/login?next=/app/projects/${id}/bom`);
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  if (!UUID.test(id)) notFound();
  const project = await serverGet<Project>(`/projects/${id}`);
  if (!project) notFound();
  const wanted = revision && /^\d{1,4}$/.test(revision) ? Number(revision) : project.current_revision.revision_number;
  if (!project.revisions.some((r) => r.revision_number === wanted)) notFound();
  const [boms, docs, books] = await Promise.all([
    serverGet<BomSummary[]>(`/projects/${id}/boms`),
    serverGet<DocumentRow[]>(`/projects/${id}/documents`),
    MANAGER_ROLES.has(mine.role) ? serverGet<AccountingStatus>("/accounting/status") : Promise.resolve(null),
  ]);
  const all = boms ?? [];
  const mineRev = all.filter((b) => b.revision_number === wanted);
  const chosenId = bom && UUID.test(bom) && all.some((b) => b.id === bom) ? bom : (mineRev.find((b) => b.status === "draft") ?? mineRev[0])?.id;
  const chosen = chosenId ? await serverGet<Bom>(`/projects/${id}/boms/${chosenId}`) : null;
  const shownRev = chosen?.revision_number ?? wanted;
  return (
    <>
      <PageHeader
        back={{ href: `/app/projects/${id}`, label: project.name }}
        title="Bill of materials & proposal"
        description={`Build the bill of materials for ${project.code}, revision ${shownRev}, price each item from supplier offers, release it, then make the customer proposal and BOM files.`}
      />
      <BomEditor
        key={`${id}-${shownRev}-${chosen?.id ?? "none"}`}
        projectId={id}
        revisionNumber={shownRev}
        projectCurrency={project.currency_code}
        canEdit={CRM_WRITER_ROLES.has(mine.role)}
        initialBom={chosen}
        boms={all}
        initialDocs={docs ?? []}
        canInvoice={!!books?.set_up && !!books.features.invoices}
      />
    </>
  );
}

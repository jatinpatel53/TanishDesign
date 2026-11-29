import Link from "next/link";
import { redirect } from "next/navigation";

import ProjectList from "@/components/projects/ProjectList";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { getMe, serverGet } from "@/lib/api";
import { type ProjectPage, STATUS_LABEL } from "@/lib/projects";
import { CRM_WRITER_ROLES } from "@/lib/roles";

export const dynamic = "force-dynamic";

type Search = { q?: string; state?: string };
const STATES = ["open", "all", ...Object.keys(STATUS_LABEL)];

export default async function ProjectsPage({ searchParams }: { searchParams: Promise<Search> }) {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/projects");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const canAdd = CRM_WRITER_ROLES.has(mine.role);
  const sp = await searchParams;
  const state = sp.state && STATES.includes(sp.state) ? sp.state : "open";
  const filters = new URLSearchParams();
  if (sp.q?.trim()) filters.set("q", sp.q.trim().slice(0, 100));
  if (state !== "open") filters.set("state", state);
  const query = filters.toString();
  const page = await serverGet<ProjectPage>(`/projects${query ? `?${query}` : ""}`);
  const chips: { value: string; label: string }[] = [
    { value: "open", label: "Open" },
    { value: "won", label: "Won" },
    { value: "completed", label: "Completed" },
    { value: "lost", label: "Lost" },
    { value: "all", label: "All" },
  ];
  const href = (v: string) => {
    const x = new URLSearchParams();
    if (sp.q?.trim()) x.set("q", sp.q.trim());
    if (v !== "open") x.set("state", v);
    const s = x.toString();
    return `/app/projects${s ? `?${s}` : ""}`;
  };

  return (
    <div>
      <PageHeader
        title="Projects"
        description="Every solar proposal, from first estimate to released design."
        actions={
          canAdd && (
            <Link href="/app/projects/new" className="btn btn-primary">
              <Icon name="plus" className="h-4 w-4" />
              Start project
            </Link>
          )
        }
      />
      <div className="card card-body flex flex-wrap items-center gap-3">
        <form method="get" role="search" className="flex min-w-[16rem] flex-1 gap-2">
          {state !== "open" && <input type="hidden" name="state" value={state} />}
          <span className="relative flex-1">
            <Icon name="search" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input name="q" defaultValue={sp.q ?? ""} placeholder="Project, customer, site, city or PRJ number" aria-label="Search projects" className="input pl-9" />
          </span>
          <button type="submit" className="btn btn-secondary">Search</button>
        </form>
        <nav aria-label="Filter by status" className="flex flex-wrap gap-1">
          {chips.map((c) => (
            <Link
              key={c.value}
              href={href(c.value)}
              aria-current={state === c.value ? "page" : undefined}
              className={`rounded-full px-3 py-1.5 text-sm font-medium ${state === c.value ? "bg-brand text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`}
            >
              {c.label}
            </Link>
          ))}
        </nav>
      </div>
      {page ? (
        <ProjectList key={query} initial={page} query={query} filtered={query.length > 0} canAdd={canAdd} />
      ) : (
        <p className="alert-error mt-6">Projects could not be loaded.</p>
      )}
    </div>
  );
}

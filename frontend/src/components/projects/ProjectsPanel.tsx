import Link from "next/link";

import ProjectStatusBadge from "@/components/projects/ProjectStatusBadge";
import Icon from "@/components/ui/Icon";
import { fmtDecimal } from "@/lib/crm";
import { type ProjectSummary, SYSTEM_TYPE_LABEL } from "@/lib/projects";

type Props = { projects: ProjectSummary[] | null; startHref: string | null; showSite?: boolean; empty: string };

/** Projects for one customer or one site, shown on that record's page. */
export default function ProjectsPanel({ projects, startHref, showSite = false, empty }: Props) {
  return (
    <section className="card">
      <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div>
          <h2 className="section-title">Projects</h2>
          <p className="hint">Proposals and designs, newest first.</p>
        </div>
        {startHref && (
          <Link href={startHref} className="btn btn-primary btn-sm shrink-0 whitespace-nowrap">
            <Icon name="plus" className="h-4 w-4" />
            Start project
          </Link>
        )}
      </div>
      {projects === null ? (
        <p className="alert-error m-5">Projects could not be loaded.</p>
      ) : projects.length === 0 ? (
        <p className="p-5 text-sm text-slate-500">{empty}</p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {projects.map((p) => (
            <li key={p.id}>
              <Link href={`/app/projects/${p.id}`} className="flex items-center gap-3 px-5 py-3 hover:bg-slate-50">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium text-slate-900">{p.name}</span>
                  <span className="block truncate text-xs text-slate-500">
                    <span className="font-mono">{p.code}</span>
                    {showSite && ` · ${p.site_name}`} · {SYSTEM_TYPE_LABEL[p.system_type]}
                    {p.capacity_kwp && ` · ${fmtDecimal(p.capacity_kwp)} kWp`}
                  </span>
                </span>
                <ProjectStatusBadge status={p.status} />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

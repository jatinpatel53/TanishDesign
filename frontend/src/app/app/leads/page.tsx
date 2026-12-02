import Link from "next/link";
import { redirect } from "next/navigation";

import LeadBoard from "@/components/leads/LeadBoard";
import LeadList from "@/components/leads/LeadList";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import StatCard from "@/components/ui/StatCard";
import { getMe, type Member, serverGet } from "@/lib/api";
import { fmtDecimal } from "@/lib/crm";
import { type Board, LEAD_WRITER_ROLES, type LeadPage, type LeadStats, PRIORITY_LABEL, rupees, SOURCE_LABEL, SOURCES, STAGE_LABEL, type Stage } from "@/lib/leads";

export const dynamic = "force-dynamic";

type Search = { view?: string; q?: string; stage?: string; assigned?: string; source?: string; priority?: string; due?: string; sort?: string };

const STAGE_FILTERS = ["open", "all", "closed", "new", "contacted", "site_visit", "proposal", "negotiation", "won", "lost"];

export default async function LeadsPage({ searchParams }: { searchParams: Promise<Search> }) {
  const me = await getMe();
  if (!me) redirect("/login?next=/app/leads");
  const mine = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  if (!mine) redirect("/app");
  const sp = await searchParams;
  const board = sp.view === "board";

  const f = new URLSearchParams();
  if (sp.q?.trim()) f.set("q", sp.q.trim().slice(0, 100));
  if (sp.assigned && /^(me|unassigned|[0-9a-f-]{36})$/i.test(sp.assigned)) f.set("assigned", sp.assigned);
  if (sp.priority && sp.priority in PRIORITY_LABEL) f.set("priority", sp.priority);
  if (!board) {
    if (sp.stage && STAGE_FILTERS.includes(sp.stage)) f.set("stage", sp.stage);
    if (sp.source && (SOURCES as string[]).includes(sp.source)) f.set("source", sp.source);
    if (sp.due && ["overdue", "today", "none"].includes(sp.due)) f.set("due", sp.due);
    if (sp.sort && ["newest", "updated"].includes(sp.sort)) f.set("sort", sp.sort);
  }
  const query = f.toString();
  const [stats, members, page, pipeline] = await Promise.all([
    serverGet<LeadStats>("/leads/summary"),
    serverGet<Member[]>("/organization/members"),
    board ? null : serverGet<LeadPage>(`/leads${query ? `?${query}` : ""}`),
    board ? serverGet<Board>(`/leads/board${query ? `?${query}` : ""}`) : null,
  ]);
  const canEdit = LEAD_WRITER_ROLES.has(mine.role);
  const viewHref = (v: "list" | "board") => {
    const p = new URLSearchParams(query);
    if (v === "board") p.set("view", "board");
    return `/app/leads${p.size ? `?${p}` : ""}`;
  };

  return (
    <div>
      <PageHeader
        title="Leads"
        description="Every enquiry, from the first call to a signed order. Plan the next follow-up each time you speak to someone."
        actions={
          <>
            <Link href="/app/leads/capture" className="btn btn-secondary">
              <Icon name="link" className="h-4 w-4" /> Enquiry form
            </Link>
            {canEdit && (
              <Link href="/app/leads/import" className="btn btn-secondary">
                <Icon name="upload" className="h-4 w-4" /> Import
              </Link>
            )}
            {mine.role !== "viewer" && (
              <a href={`/api/v1/leads/export.csv?${new URLSearchParams({ ...Object.fromEntries(f), stage: f.get("stage") ?? "all" })}`} className="btn btn-secondary">
                <Icon name="download" className="h-4 w-4" /> Export
              </a>
            )}
            {canEdit && (
              <Link href="/app/leads/new" className="btn btn-primary">
                <Icon name="plus" className="h-4 w-4" /> Add lead
              </Link>
            )}
          </>
        }
      />

      {stats && (
        <section aria-label="Pipeline" className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="Open leads" value={stats.open} icon="funnel" hint={`${stats.new_this_week} new this week · ${stats.unassigned} unassigned`} href="/app/leads" />
          <StatCard
            label="Follow-ups due"
            value={stats.overdue + stats.due_today}
            icon="clock"
            tone={stats.overdue > 0 ? "sun" : "slate"}
            hint={`${stats.overdue} overdue · ${stats.due_today} later today`}
            href="/app/leads?due=today"
          />
          <StatCard label="Open pipeline" value={rupees(stats.open_value)} icon="sun" tone="sun" hint={`${fmtDecimal(stats.open_kwp)} kWp`} />
          <StatCard
            label="Won, last 90 days"
            value={stats.won_90d}
            icon="check"
            hint={stats.win_rate_pct === null ? "No leads closed yet" : `${stats.win_rate_pct}% of closed leads won · ${stats.lost_90d} lost`}
            href="/app/leads?stage=won&sort=updated"
          />
        </section>
      )}

      <form method="get" className="card card-body flex flex-wrap items-end gap-3" role="search">
        {board && <input type="hidden" name="view" value="board" />}
        <label className="field-label min-w-[14rem] flex-1">
          Search
          <span className="relative block">
            <Icon name="search" className="pointer-events-none absolute left-3 top-1/2 mt-0.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input name="q" defaultValue={sp.q ?? ""} placeholder="Name, mobile, email, city or LD-number" className="input pl-9" />
          </span>
        </label>
        {!board && (
          <label className="field-label">
            Stage
            <select name="stage" defaultValue={f.get("stage") ?? "open"} className="input">
              <option value="open">All open</option>
              {(["new", "contacted", "site_visit", "proposal", "negotiation", "won", "lost"] as Stage[]).map((s) => (
                <option key={s} value={s}>{STAGE_LABEL[s]}</option>
              ))}
              <option value="closed">Won or lost</option>
              <option value="all">Everything</option>
            </select>
          </label>
        )}
        <label className="field-label">
          Owner
          <select name="assigned" defaultValue={f.get("assigned") ?? ""} className="input">
            <option value="">Anyone</option>
            <option value="me">Me</option>
            <option value="unassigned">Unassigned</option>
            {(members ?? []).filter((m) => m.user_id !== me.user.id).map((m) => (
              <option key={m.user_id} value={m.user_id}>{m.full_name}</option>
            ))}
          </select>
        </label>
        {!board && (
          <>
            <label className="field-label">
              Follow-up
              <select name="due" defaultValue={f.get("due") ?? ""} className="input">
                <option value="">Any</option>
                <option value="overdue">Overdue</option>
                <option value="today">Due by today</option>
                <option value="none">None planned</option>
              </select>
            </label>
            <label className="field-label">
              Source
              <select name="source" defaultValue={f.get("source") ?? ""} className="input">
                <option value="">Any</option>
                {SOURCES.map((s) => (
                  <option key={s} value={s}>{SOURCE_LABEL[s]}</option>
                ))}
              </select>
            </label>
          </>
        )}
        <label className="field-label">
          Priority
          <select name="priority" defaultValue={f.get("priority") ?? ""} className="input">
            <option value="">Any</option>
            <option value="hot">Hot</option>
            <option value="warm">Warm</option>
            <option value="cold">Cold</option>
          </select>
        </label>
        {!board && (
          <label className="field-label">
            Order
            <select name="sort" defaultValue={f.get("sort") ?? ""} className="input">
              <option value="">Follow-up first</option>
              <option value="newest">Newest first</option>
              <option value="updated">Recently updated</option>
            </select>
          </label>
        )}
        <button type="submit" className="btn btn-secondary">Apply</button>
        <div className="ml-auto inline-flex overflow-hidden rounded-lg ring-1 ring-slate-200" role="group" aria-label="View">
          <Link href={viewHref("list")} aria-current={!board ? "page" : undefined} className={`px-3 py-2 text-sm font-medium ${!board ? "bg-brand text-white" : "bg-white text-slate-600 hover:bg-slate-50"}`}>
            List
          </Link>
          <Link href={viewHref("board")} aria-current={board ? "page" : undefined} className={`px-3 py-2 text-sm font-medium ${board ? "bg-brand text-white" : "bg-white text-slate-600 hover:bg-slate-50"}`}>
            Pipeline
          </Link>
        </div>
      </form>

      {board ? (
        pipeline ? <LeadBoard key={query} initial={pipeline} canEdit={canEdit} /> : <p className="alert-error mt-6">The pipeline could not be loaded.</p>
      ) : page ? (
        <LeadList key={query} initial={page} query={query} filtered={query.length > 0 && query !== "stage=open"} canEdit={canEdit} />
      ) : (
        <p className="alert-error mt-6">Leads could not be loaded.</p>
      )}

      {stats && stats.sources.length > 0 && (
        <section className="card mt-8 overflow-x-auto">
          <h2 className="section-title px-6 pt-4">Where leads came from (last 90 days)</h2>
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Source</th>
                <th scope="col" className="text-right">Leads</th>
                <th scope="col" className="text-right">Won</th>
              </tr>
            </thead>
            <tbody>
              {stats.sources.map((s) => (
                <tr key={s.source}>
                  <td>
                    <Link href={`/app/leads?stage=all&source=${s.source}`} className="link">{SOURCE_LABEL[s.source]}</Link>
                  </td>
                  <td className="text-right tabular-nums">{s.leads}</td>
                  <td className="text-right tabular-nums">{s.won}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
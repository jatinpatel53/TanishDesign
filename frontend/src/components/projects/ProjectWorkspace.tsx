"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { RevisionBadge } from "@/components/projects/ProjectStatusBadge";
import Icon, { type IconName } from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { apiCall, apiGet, apiPost, describeError } from "@/lib/client";
import { fmtDecimal } from "@/lib/crm";
import {
  ASSUMPTION_FIELDS,
  ASSUMPTION_KEYS,
  type AssumptionKey,
  fmtDateTime,
  fmtLakh,
  type Project,
  type ProjectStatus,
  type Revision,
  revisionLabel,
  STATUS_LABEL,
  SYSTEM_TYPE_LABEL,
} from "@/lib/projects";

type Values = Record<AssumptionKey, string>;
type SaveState = "saved" | "dirty" | "saving" | "invalid" | "error" | "conflict";
type Props = { initial: Project; canEdit: boolean; canReview: boolean };

const GROUPS: { key: "system" | "energy" | "money"; title: string; icon: IconName }[] = [
  { key: "system", title: "System", icon: "sun" },
  { key: "energy", title: "Energy", icon: "bolt" },
  { key: "money", title: "Tariff and cost", icon: "tag" },
];
const NUMBER = /^\d+(\.\d+)?$/;

function toValues(r: Revision): Values {
  return Object.fromEntries(ASSUMPTION_KEYS.map((k) => [k, r.assumptions[k] ?? ""])) as Values;
}

function payload(v: Values) {
  return Object.fromEntries(ASSUMPTION_KEYS.map((k) => [k, v[k].trim() === "" ? null : v[k].trim()]));
}

function invalidKeys(v: Values): Set<AssumptionKey> {
  return new Set(ASSUMPTION_KEYS.filter((k) => v[k].trim() !== "" && !NUMBER.test(v[k].trim())));
}

function Kpi({ label, value, sub, icon }: { label: string; value: string | null; sub?: string; icon: IconName }) {
  return (
    <div className="min-w-0 rounded-xl bg-white/80 p-3 ring-1 sm:p-4 ring-slate-200/70 backdrop-blur">
      <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-slate-500">
        <Icon name={icon} className="h-4 w-4 text-amber-600" />
        {label}
      </div>
      <p className="mt-1 text-xl font-semibold tabular-nums text-slate-900 sm:text-2xl">{value ?? <span className="text-base font-normal text-slate-400">Needs capacity</span>}</p>
      {sub && <p className="text-xs text-slate-500">{sub}</p>}
    </div>
  );
}

function SaveIndicator({ state, at, onReload }: { state: SaveState; at: string; onReload: () => void }) {
  const map: Record<SaveState, [string, string]> = {
    saved: ["text-emerald-700", `All changes saved · ${fmtDateTime(at)}`],
    dirty: ["text-slate-500", "Unsaved changes…"],
    saving: ["text-slate-500", "Saving…"],
    invalid: ["text-amber-700", "Fix the highlighted fields to save"],
    error: ["text-red-700", "Could not save. Retrying when you edit again."],
    conflict: ["text-red-700", "Someone else saved this revision."],
  };
  const [tone, text] = map[state];
  return (
    <span role="status" aria-live="polite" className={`inline-flex items-center gap-2 text-sm ${tone}`}>
      {state === "saved" && <Icon name="check" className="h-4 w-4" />}
      {text}
      {state === "conflict" && (
        <button type="button" onClick={onReload} className="link">Load their version</button>
      )}
    </span>
  );
}

export default function ProjectWorkspace({ initial, canEdit, canReview }: Props) {
  const [p, setP] = useState(initial);
  const [rev, setRev] = useState(initial.current_revision);
  const [values, setValues] = useState<Values>(() => toValues(initial.current_revision));
  const [save, setSave] = useState<SaveState>("saved");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(p.name);
  const [notes, setNotes] = useState(p.notes ?? "");
  const [releaseOpen, setReleaseOpen] = useState(false);
  const [releaseNote, setReleaseNote] = useState("");

  const valuesRef = useRef(values);
  const versionRef = useRef(rev.lock_version);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inFlight = useRef<Promise<boolean> | null>(null);
  const dirtyRef = useRef(false);
  // Bumped whenever fresh data is loaded, so a save answered after that is ignored.
  const genRef = useRef(0);
  const conflictRef = useRef(false);

  const editable = canEdit && rev.editable;
  const bad = invalidKeys(values);

  const load = useCallback((proj: Project) => {
    genRef.current += 1;
    conflictRef.current = false;
    if (timer.current) clearTimeout(timer.current);
    setP(proj);
    setRev(proj.current_revision);
    const v = toValues(proj.current_revision);
    setValues(v);
    valuesRef.current = v;
    versionRef.current = proj.current_revision.lock_version;
    dirtyRef.current = false;
    setSave("saved");
    setSaveError(null);
  }, []);

  const reload = useCallback(async () => {
    const res = await apiGet<Project>(`/projects/${p.id}`);
    if (res.ok) load(res.data);
    else setError(describeError(res.error));
  }, [p.id, load]);

  // One save loop at a time; it keeps going while edits arrive during a save.
  const doSave = useCallback((): Promise<boolean> => {
    if (inFlight.current) return inFlight.current;
    const gen = genRef.current;
    const loop = async (): Promise<boolean> => {
      while (dirtyRef.current) {
        if (conflictRef.current) return false;
        const sent = valuesRef.current;
        if (invalidKeys(sent).size) {
          setSave("invalid");
          return false;
        }
        setSave("saving");
        const res = await apiCall<Revision>("PATCH", `/projects/${p.id}/revisions/${rev.revision_number}`, {
          lock_version: versionRef.current,
          assumptions: payload(sent),
        });
        if (gen !== genRef.current) return false;
        if (!res.ok) {
          if (res.error.code === "revision_conflict") {
            conflictRef.current = true;
            setSave("conflict");
          } else {
            setSave("error");
            setSaveError(describeError(res.error));
          }
          return false;
        }
        versionRef.current = res.data.lock_version;
        setRev(res.data);
        setP((x) => ({ ...x, capacity_kwp: res.data.assumptions.capacity_kwp }));
        setSaveError(null);
        if (valuesRef.current === sent) dirtyRef.current = false;
      }
      if (gen === genRef.current) setSave("saved");
      return true;
    };
    inFlight.current = loop().finally(() => {
      inFlight.current = null;
    });
    return inFlight.current;
  }, [p.id, rev.revision_number]);

  function change(k: AssumptionKey, v: string) {
    const next = { ...valuesRef.current, [k]: v };
    valuesRef.current = next;
    setValues(next);
    dirtyRef.current = true;
    if (save !== "conflict") setSave(invalidKeys(next).size ? "invalid" : "dirty");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void doSave(), 800);
  }

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (dirtyRef.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  async function step(path: string, body?: unknown) {
    setBusy(true);
    setError(null);
    if (timer.current) clearTimeout(timer.current);
    if (!(await doSave())) {
      setBusy(false);
      return setError("Save your changes first.");
    }
    const res = await apiPost<Revision>(`/projects/${p.id}/revisions${path}`, body);
    if (!res.ok) {
      setBusy(false);
      return setError(describeError(res.error));
    }
    await reload();
    setBusy(false);
  }

  async function patchProject(body: Partial<{ status: ProjectStatus; name: string; notes: string | null }>) {
    setBusy(true);
    setError(null);
    const res = await apiCall<Project>("PATCH", `/projects/${p.id}`, body);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setP((x) => ({ ...x, ...res.data, current_revision: x.current_revision }));
    setEditing(false);
  }

  const e = rev.estimate;
  const n = rev.revision_number;
  const hasOpen = p.revisions.some((r) => r.status === "draft" || r.status === "engineering_review");
  const siteRoof = p.site_roof_area_m2 ? Number(p.site_roof_area_m2) : null;
  const roofShort = siteRoof !== null && e.roof_area_needed_m2 !== null && Number(e.roof_area_needed_m2) > siteRoof;

  return (
    <div>
      <PageHeader
        back={{ href: "/app/projects", label: "Projects" }}
        title={p.name}
        description={
          <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-mono">{p.code}</span>
            <span aria-hidden>·</span>
            <Link href={`/app/customers/${p.customer_id}`} className="link">{p.customer_name}</Link>
            <span aria-hidden>·</span>
            <Link href={`/app/sites/${p.site_id}`} className="link">{p.site_name}{p.site_city && `, ${p.site_city}`}</Link>
            <span aria-hidden>·</span>
            <span>{SYSTEM_TYPE_LABEL[p.system_type]}</span>
          </span>
        }
        actions={
          canEdit ? (
            <>
              <label className="sr-only" htmlFor="project-status">Project status</label>
              <select
                id="project-status"
                value={p.status}
                disabled={busy}
                onChange={(ev) => patchProject({ status: ev.target.value as ProjectStatus })}
                className="input w-auto"
              >
                {(Object.keys(STATUS_LABEL) as ProjectStatus[]).map((s) => (
                  <option key={s} value={s}>{STATUS_LABEL[s]}</option>
                ))}
              </select>
              <button type="button" onClick={() => setEditing((x) => !x)} className="btn btn-secondary">
                <Icon name="edit" className="h-4 w-4" />
                Edit details
              </button>
            </>
          ) : undefined
        }
      />
      {error && <p role="alert" className="alert-error mb-4">{error}</p>}

      {editing && (
        <section className="card card-body mb-6 max-w-3xl space-y-4">
          <label className="field-label">
            Project name
            <input value={name} onChange={(ev) => setName(ev.target.value)} maxLength={200} className="input" />
          </label>
          <label className="field-label">
            Notes
            <textarea value={notes} onChange={(ev) => setNotes(ev.target.value)} rows={3} maxLength={4000} className="input" />
          </label>
          <div className="flex gap-2">
            <button type="button" disabled={busy || !name.trim()} onClick={() => patchProject({ name: name.trim(), notes: notes.trim() || null })} className="btn btn-primary">
              Save details
            </button>
            <button type="button" onClick={() => setEditing(false)} className="btn btn-ghost">Cancel</button>
          </div>
        </section>
      )}

      <section aria-label="Estimate" className="mb-6 rounded-2xl bg-gradient-to-br from-amber-50 via-white to-teal-50 p-4 ring-1 ring-amber-100 sm:p-6">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Kpi icon="sun" label="System size" value={rev.assumptions.capacity_kwp ? `${fmtDecimal(rev.assumptions.capacity_kwp)} kWp` : null} sub={e.inverter_ac_kw ? `About ${fmtDecimal(e.inverter_ac_kw)} kW inverter` : undefined} />
          <Kpi icon="bolt" label="Yearly generation" value={e.annual_generation_kwh ? `${fmtDecimal(e.annual_generation_kwh)} kWh` : null} sub={e.monthly_generation_kwh ? `About ${fmtDecimal(e.monthly_generation_kwh)} kWh a month` : undefined} />
          <Kpi icon="tag" label="Yearly savings" value={fmtLakh(e.annual_savings)} sub={e.lifetime_savings ? `${fmtLakh(e.lifetime_savings)} over 25 years` : undefined} />
          <Kpi
            icon="activity"
            label="Payback"
            value={e.simple_payback_years ? `${e.simple_payback_years} years` : e.annual_generation_kwh ? "Add the cost" : null}
            sub={e.capex_total ? `Investment ${fmtLakh(e.capex_total)}` : undefined}
          />
        </div>
        <p className="mt-3 text-xs text-slate-500">
          A first estimate from the assumptions below, for the sales conversation. The engineering design replaces it before a proposal is released.
        </p>
      </section>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <section className="card">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="section-title">Design assumptions · {revisionLabel(n)}</h2>
                <RevisionBadge status={rev.status} />
              </div>
              {editable && <SaveIndicator state={save} at={rev.updated_at} onReload={reload} />}
            </div>
            {saveError && <p role="alert" className="alert-error mx-5 mt-4">{saveError}</p>}
            {!rev.editable && (
              <p className="mx-5 mt-4 rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-600">
                {rev.status === "engineering_review"
                  ? "This revision is with engineering for review, so it is locked. An engineer can return it for changes or release it."
                  : rev.status === "released"
                    ? `Released ${fmtDateTime(rev.released_at)}${rev.released_by_name ? ` by ${rev.released_by_name}` : ""}. Released revisions never change; start a new revision to make changes.`
                    : "This revision was replaced by a newer release and is kept for the record."}
              </p>
            )}
            <div className="space-y-6 p-5">
              {GROUPS.map((g) => (
                <fieldset key={g.key}>
                  <legend className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800">
                    <Icon name={g.icon} className="h-4 w-4 text-brand" />
                    {g.title}
                  </legend>
                  <div className="grid gap-4 sm:grid-cols-2">
                    {ASSUMPTION_FIELDS.filter((f) => f.group === g.key).map((f) => (
                      <label key={f.key} className="field-label">
                        <span className="flex justify-between gap-2">
                          {f.label}
                          {f.unit && <span className="font-normal text-slate-400">{f.unit}</span>}
                        </span>
                        <input
                          inputMode="decimal"
                          value={values[f.key]}
                          disabled={!editable}
                          onChange={(ev) => change(f.key, ev.target.value)}
                          onBlur={() => {
                            if (dirtyRef.current) {
                              if (timer.current) clearTimeout(timer.current);
                              void doSave();
                            }
                          }}
                          aria-invalid={bad.has(f.key)}
                          className={`input tabular-nums ${bad.has(f.key) ? "border-red-400 ring-red-200" : ""}`}
                        />
                        <span className={`hint ${bad.has(f.key) ? "text-red-700" : ""}`}>{bad.has(f.key) ? "Enter a plain number, like 12.5" : f.hint}</span>
                      </label>
                    ))}
                  </div>
                </fieldset>
              ))}
            </div>
            {(canEdit || canReview) && (
              <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 bg-slate-50/60 px-5 py-4">
                {rev.status === "draft" && canEdit && (
                  <button type="button" disabled={busy || save === "conflict"} onClick={() => step(`/${n}/submit`)} className="btn btn-primary">
                    <Icon name="shield" className="h-4 w-4" />
                    Send for engineering review
                  </button>
                )}
                {rev.status === "engineering_review" && canReview && (
                  <>
                    <button type="button" disabled={busy} onClick={() => step(`/${n}/return`)} className="btn btn-secondary">
                      Return for changes
                    </button>
                    <button type="button" disabled={busy} onClick={() => setReleaseOpen(true)} className="btn btn-primary">
                      <Icon name="check" className="h-4 w-4" />
                      Release {revisionLabel(n)}
                    </button>
                  </>
                )}
                {rev.status === "engineering_review" && !canReview && (
                  <span className="text-sm text-slate-500">Waiting for an engineer or admin to review.</span>
                )}
                {!hasOpen && canEdit && (
                  <button type="button" disabled={busy} onClick={() => step("")} className="btn btn-primary">
                    <Icon name="plus" className="h-4 w-4" />
                    Start revision {revisionLabel(n + 1)}
                  </button>
                )}
              </div>
            )}
            {releaseOpen && (
              <div className="space-y-3 border-t border-slate-100 px-5 py-4">
                <label className="field-label">
                  Release note (optional)
                  <input
                    autoFocus
                    value={releaseNote}
                    onChange={(ev) => setReleaseNote(ev.target.value)}
                    maxLength={2000}
                    placeholder="For example: Issued for quotation"
                    className="input"
                  />
                  <span className="hint">Releasing locks {revisionLabel(n)} for good{p.revisions.some((r) => r.status === "released") ? " and supersedes the previous release" : ""}.</span>
                </label>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={async () => {
                      await step(`/${n}/release`, { note: releaseNote.trim() || null });
                      setReleaseOpen(false);
                      setReleaseNote("");
                    }}
                    className="btn btn-primary"
                  >
                    Release now
                  </button>
                  <button type="button" onClick={() => setReleaseOpen(false)} className="btn btn-ghost">Cancel</button>
                </div>
              </div>
            )}
          </section>
        </div>

        <aside className="space-y-6">
          <section className="overflow-hidden rounded-2xl bg-gradient-to-br from-slate-900 to-blue-950 p-5 text-white shadow-sm">
            <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-amber-300">
              <Icon name="grid" className="h-4 w-4" />
              Roof layout
            </div>
            <p className="mt-2 text-sm text-slate-200">
              Draw the roofs and obstacles, then fill them with modules. The layout sets the system size of {revisionLabel(n)}.
            </p>
            <Link href={`/app/projects/${p.id}/design`} className="btn mt-4 w-full bg-amber-400 text-slate-900 hover:bg-amber-300">
              {editable ? "Open design studio" : "View roof layout"}
              <Icon name="arrow" className="h-4 w-4" />
            </Link>
          </section>

          <section className="card card-body">
            <div className="flex items-center gap-2">
              <Icon name="bolt" className="h-5 w-5 text-amber-500" />
              <h2 className="section-title">String check</h2>
            </div>
            <p className="mt-2 text-sm text-slate-600">
              Check string voltage and MPPT current against the module and inverter datasheets for {revisionLabel(n)}.
            </p>
            <Link href={`/app/projects/${p.id}/checks?revision=${n}`} className="btn btn-secondary mt-4 w-full">
              Open string check
              <Icon name="arrow" className="h-4 w-4" />
            </Link>
          </section>

          <section className="card card-body">
            <div className="flex items-center gap-2">
              <Icon name="box" className="h-5 w-5 text-teal-600" />
              <h2 className="section-title">Bill of materials &amp; proposal</h2>
            </div>
            <p className="mt-2 text-sm text-slate-600">
              Price the modules and inverter for {revisionLabel(n)}, release the bill of materials, and make the customer proposal.
            </p>
            <Link href={`/app/projects/${p.id}/bom?revision=${n}`} className="btn btn-secondary mt-4 w-full">
              Open bill of materials
              <Icon name="arrow" className="h-4 w-4" />
            </Link>
          </section>

          <section className="card card-body">
            <h2 className="section-title">Fit with the site</h2>
            <dl className="mt-3 space-y-3 text-sm">
              <div className="flex justify-between gap-3">
                <dt className="text-slate-500">Roof area needed</dt>
                <dd className={`font-medium tabular-nums ${roofShort ? "text-red-700" : "text-slate-900"}`}>{fmtDecimal(e.roof_area_needed_m2, "m²") ?? "–"}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-slate-500">Usable roof at site</dt>
                <dd className="font-medium tabular-nums text-slate-900">{fmtDecimal(p.site_roof_area_m2, "m²") ?? "Not surveyed"}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-slate-500">Covers monthly use</dt>
                <dd className="font-medium tabular-nums text-slate-900">{e.consumption_offset_pct ? `${e.consumption_offset_pct}%` : p.site_monthly_consumption_kwh ? "–" : "Use not recorded"}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-slate-500">25-year generation</dt>
                <dd className="font-medium tabular-nums text-slate-900">{fmtDecimal(e.lifetime_generation_kwh, "kWh") ?? "–"}</dd>
              </div>
            </dl>
            {roofShort && <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-800">The array needs more roof than the survey recorded. Check the usable area or reduce the size.</p>}
          </section>

          <section className="card">
            <h2 className="section-title border-b border-slate-100 px-5 py-4">Revision history</h2>
            <ol className="divide-y divide-slate-100">
              {p.revisions.map((r) => (
                <li key={r.id} className={`px-5 py-3 text-sm ${r.revision_number === n ? "bg-brand-soft/30" : ""}`}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900">{revisionLabel(r.revision_number)}</span>
                    <RevisionBadge status={r.status} />
                  </div>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {r.released_at
                      ? `Released ${fmtDateTime(r.released_at)}${r.released_by_name ? ` by ${r.released_by_name}` : ""}`
                      : `Started ${fmtDateTime(r.created_at)}${r.created_by_name ? ` by ${r.created_by_name}` : ""}`}
                  </p>
                  {r.release_note && <p className="mt-1 text-xs italic text-slate-600">“{r.release_note}”</p>}
                  <Link href={`/app/projects/${p.id}/design?revision=${r.revision_number}`} className="link mt-1 inline-block text-xs">Roof layout</Link>
                </li>
              ))}
            </ol>
          </section>

          {p.notes && (
            <section className="card card-body">
              <h2 className="section-title">Notes</h2>
              <p className="mt-2 whitespace-pre-line text-sm text-slate-700">{p.notes}</p>
            </section>
          )}

          <section className="card card-body border-dashed">
            <h2 className="section-title">Coming next</h2>
            <p className="mt-1 text-sm text-slate-500">
              String sizing, cable checks and a bill of materials from your catalogue, then a branded proposal.
            </p>
          </section>
        </aside>
      </div>
    </div>
  );
}

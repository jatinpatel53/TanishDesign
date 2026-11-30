"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import Icon from "@/components/ui/Icon";
import type { Product, ProductPage } from "@/lib/catalogue";
import { apiGet, apiPost, describeError } from "@/lib/client";
import {
  SEVERITY_LABEL,
  SEVERITY_ORDER,
  STATUS_LABEL,
  STATUS_STYLE,
  type Finding,
  type Run,
  type RunStatus,
  type RunSummary,
  type Severity,
} from "@/lib/engineering";

type Row = { mppt: number; modules_per_string: string; strings: string };
type Inverter = { product_id: string; version_id: string; label: string };

export type StringCheckProps = {
  projectId: string;
  revisionNumber: number;
  moduleName: string | null;
  moduleFromCatalogue: boolean;
  layoutModules: number;
  canRun: boolean;
  initialRuns: RunSummary[];
  initialRun: Run | null;
};

function Badge({ status, label }: { status: RunStatus | Severity; label: string }) {
  return <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${STATUS_STYLE[status]}`}>{label}</span>;
}

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function fromRun(run: Run | null): { inverter: Inverter | null; count: string; rows: Row[]; tmin: string; tmax: string; note: string } {
  if (!run) return { inverter: null, count: "1", rows: [{ mppt: 1, modules_per_string: "", strings: "1" }], tmin: "", tmax: "", note: "" };
  const r = run.request;
  return {
    inverter: { product_id: r.inverter_product_id, version_id: r.inverter_spec_version_id, label: run.inverter_name ?? "Inverter" },
    count: String(r.inverter_count),
    rows: r.mppts.map((m) => ({ mppt: m.mppt, modules_per_string: String(m.modules_per_string), strings: String(m.strings) })),
    tmin: r.conditions.min_cell_temp_c ?? "",
    tmax: r.conditions.max_cell_temp_c ?? "",
    note: r.conditions.note ?? "",
  };
}

function InverterPicker({ onPick, onClose }: { onPick: (i: Inverter) => void; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<Product[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const t = setTimeout(async () => {
      const lists = await Promise.all(
        ["string_inverter", "hybrid_inverter"].map((category) => {
          const params = new URLSearchParams({ category, limit: "30" });
          if (q.trim()) params.set("q", q.trim());
          return apiGet<ProductPage>(`/catalogue/products?${params}`);
        }),
      );
      if (!live) return;
      const bad = lists.find((l) => !l.ok);
      if (bad && !bad.ok) return setError(describeError(bad.error));
      setError(null);
      setItems(lists.flatMap((l) => (l.ok ? l.data.items : [])));
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [q]);

  return (
    <div className="mt-2 space-y-2 rounded-lg bg-slate-50 p-2 ring-1 ring-slate-200">
      <div className="flex items-center gap-2">
        <div className="relative flex-1">
          <Icon name="search" className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search make, model or part number" aria-label="Search inverters" className="input mt-0 pl-8" />
        </div>
        <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-2 text-slate-500 hover:bg-slate-200">
          <Icon name="close" className="h-4 w-4" />
        </button>
      </div>
      {error && <p className="text-xs text-red-700">{error}</p>}
      {items === null ? (
        <p className="px-1 py-2 text-sm text-slate-500">Loading…</p>
      ) : items.length === 0 ? (
        <p className="px-1 py-2 text-sm text-slate-500">No string or hybrid inverters found. Add them under Products.</p>
      ) : (
        <ul className="max-h-64 divide-y divide-slate-200 overflow-y-auto rounded-md bg-white ring-1 ring-slate-200">
          {items.map((p) => (
            <li key={p.id}>
              <button
                type="button"
                disabled={!p.current_version}
                onClick={() =>
                  p.current_version &&
                  onPick({
                    product_id: p.id,
                    version_id: p.current_version.id,
                    label: `${[p.manufacturer?.name, p.model].filter(Boolean).join(" ")} (v${p.current_version.version_number})`,
                  })
                }
                className="w-full px-3 py-2 text-left text-sm hover:bg-brand-soft/40 disabled:cursor-not-allowed disabled:opacity-60"
              >
                <span className="block font-medium text-slate-900">{p.model}</span>
                <span className="block text-xs text-slate-500">
                  {[p.manufacturer?.name, p.mpn].filter(Boolean).join(" · ")}
                  {!p.current_version && " · No approved datasheet yet"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FindingItem({ f }: { f: Finding }) {
  const [open, setOpen] = useState(false);
  const trace = Object.entries(f.trace);
  return (
    <li className="py-3">
      <div className="flex items-start gap-3">
        <Badge status={f.severity} label={SEVERITY_LABEL[f.severity]} />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-slate-900">{f.title}</p>
          <p className="mt-0.5 text-xs text-slate-500">{f.explanation}</p>
          {f.remediation && <p className="mt-1 text-xs font-medium text-slate-700">What to do: {f.remediation}</p>}
          {trace.length > 0 && (
            <button type="button" onClick={() => setOpen(!open)} className="link mt-1 text-xs">
              {open ? "Hide working" : "Show working"}
            </button>
          )}
          {open && (
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-md bg-slate-50 p-2 font-mono text-xs text-slate-700">
              {trace.map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-slate-500">{k}</dt>
                  <dd className="break-all">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
        <span className="hidden shrink-0 font-mono text-[11px] text-slate-400 sm:block">{f.rule_id}</span>
      </div>
    </li>
  );
}

function RunResult({ run }: { run: Run }) {
  const findings = [...run.findings].sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]);
  const problems = findings.filter((f) => f.severity !== "info");
  const passed = findings.filter((f) => f.severity === "info");
  const [showPassed, setShowPassed] = useState(false);
  const o = run.outputs;
  const facts: [string, string | undefined][] = [
    ["Modules connected", String(o.modules_connected)],
    ["DC capacity", o.dc_capacity_kwp && `${o.dc_capacity_kwp} kWp`],
    ["DC/AC ratio", o.dc_ac_ratio],
    ["Module Voc at min. temp.", o.module_voc_cold_v && `${o.module_voc_cold_v} V`],
    ["Module Vmp hot / cold", o.module_vmp_hot_v && `${o.module_vmp_hot_v} / ${o.module_vmp_cold_v} V`],
    ["Module Isc at max. temp.", o.module_isc_hot_a && `${o.module_isc_hot_a} A`],
  ];
  return (
    <section className="card" aria-label="Check result">
      <div className="card-body space-y-5">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="section-title">Result</h2>
          <Badge status={run.status} label={STATUS_LABEL[run.status]} />
          <span className="text-xs text-slate-500">
            {when(run.created_at)}
            {run.created_by_name && ` · ${run.created_by_name}`} · {run.inverter_name}
          </span>
        </div>
        {run.status === "incomplete" && (
          <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700 ring-1 ring-slate-200">
            Some data is missing, so this design has not been checked in full. Fill in the items marked &ldquo;Missing data&rdquo; and run the check again.
          </p>
        )}
        {run.status === "unsupported" && (
          <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700 ring-1 ring-slate-200">This check method is not supported yet.</p>
        )}
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {facts
            .filter(([, v]) => v)
            .map(([k, v]) => (
              <div key={k} className="rounded-lg bg-slate-50 px-3 py-2 ring-1 ring-slate-200">
                <dt className="text-xs text-slate-500">{k}</dt>
                <dd className="text-sm font-semibold text-slate-900">{v}</dd>
              </div>
            ))}
        </dl>
        {o.mppts.length > 0 && (
          <div className="overflow-x-auto rounded-lg ring-1 ring-slate-200">
            <table className="data-table">
              <thead>
                <tr>
                  <th>MPPT</th>
                  <th>Strings × modules</th>
                  <th>Voc cold</th>
                  <th>Vmp hot – cold</th>
                  <th>Isc hot</th>
                  <th>Imp</th>
                </tr>
              </thead>
              <tbody>
                {o.mppts.map((m) => (
                  <tr key={m.mppt}>
                    <td className="font-medium">{m.mppt}</td>
                    <td>
                      {m.strings} × {m.modules_per_string}
                    </td>
                    <td>{m.string_voc_cold_v ? `${m.string_voc_cold_v} V` : "–"}</td>
                    <td>{m.string_vmp_hot_v ? `${m.string_vmp_hot_v} – ${m.string_vmp_cold_v} V` : "–"}</td>
                    <td>{m.mppt_isc_hot_a ? `${m.mppt_isc_hot_a} A` : "–"}</td>
                    <td>{m.mppt_imp_a ? `${m.mppt_imp_a} A` : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            {problems.length ? `${problems.length} to look at` : "Nothing to fix"}
            <span className="font-normal text-slate-500"> · {passed.length} passed</span>
          </h3>
          <ul className="divide-y divide-slate-100">
            {problems.map((f, i) => (
              <FindingItem key={`${f.rule_id}-${f.mppt}-${i}`} f={f} />
            ))}
          </ul>
          {passed.length > 0 && (
            <button type="button" onClick={() => setShowPassed(!showPassed)} className="link mt-2 text-xs">
              {showPassed ? "Hide passed checks" : `Show ${passed.length} passed checks`}
            </button>
          )}
          {showPassed && (
            <ul className="divide-y divide-slate-100">
              {passed.map((f, i) => (
                <FindingItem key={`${f.rule_id}-${f.mppt}-${i}`} f={f} />
              ))}
            </ul>
          )}
        </div>
        {run.assumptions.length > 0 && (
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Assumptions</h3>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-slate-600">
              {run.assumptions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </div>
        )}
        <p className="border-t border-slate-100 pt-3 text-[11px] text-slate-400">
          Engine {run.engine_version} · ruleset {run.ruleset_id} {run.ruleset_version} · method {run.method} · run {run.id.slice(0, 8)}
        </p>
      </div>
    </section>
  );
}

export default function StringCheck(props: StringCheckProps) {
  const { projectId, revisionNumber, canRun } = props;
  const start = fromRun(props.initialRun);
  const [inverter, setInverter] = useState<Inverter | null>(start.inverter);
  const [picking, setPicking] = useState(false);
  const [count, setCount] = useState(start.count);
  const [rows, setRows] = useState<Row[]>(start.rows);
  const [tmin, setTmin] = useState(start.tmin);
  const [tmax, setTmax] = useState(start.tmax);
  const [note, setNote] = useState(start.note);
  const [runs, setRuns] = useState(props.initialRuns);
  const [run, setRun] = useState<Run | null>(props.initialRun);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const base = `/projects/${projectId}`;
  const wired = rows.reduce((s, r) => s + (Number(r.modules_per_string) || 0) * (Number(r.strings) || 0), 0) * (Number(count) || 0);
  const setRow = (i: number, patch: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!inverter) return setError("Choose an inverter first.");
    setBusy(true);
    setError(null);
    const temp = (v: string) => (v.trim() === "" ? null : v.trim());
    const res = await apiPost<Run>(`${base}/revisions/${revisionNumber}/string-checks`, {
      inverter_product_id: inverter.product_id,
      inverter_spec_version_id: inverter.version_id,
      inverter_count: Number(count),
      mppts: rows.map((r) => ({ mppt: r.mppt, modules_per_string: Number(r.modules_per_string), strings: Number(r.strings) })),
      conditions: { min_cell_temp_c: temp(tmin), max_cell_temp_c: temp(tmax), note: note.trim() || null },
    });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setRun(res.data);
    setRuns([res.data, ...runs].slice(0, 50));
  }

  async function open(id: string) {
    const res = await apiGet<Run>(`${base}/string-checks/${id}`);
    if (res.ok) setRun(res.data);
    else setError(describeError(res.error));
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="space-y-6">
        <p className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <Icon name="alert" className="mt-0.5 h-4 w-4 shrink-0" />
          This check compares the string design with the module and inverter datasheet limits. Its rules are a draft awaiting review by a qualified solar electrical engineer. It is a design aid, not a certificate of compliance.
        </p>

        {canRun && (
          <form onSubmit={submit} className="card card-body space-y-5" aria-label="String check inputs">
            <div>
              <h2 className="section-title">Module</h2>
              {props.moduleName ? (
                <p className="mt-1 text-sm text-slate-700">
                  {props.moduleName}
                  {!props.moduleFromCatalogue && <span className="text-slate-500"> · generic size with no electrical data, so the check will be incomplete</span>}
                </p>
              ) : (
                <p className="mt-1 text-sm text-slate-500">No module chosen yet.</p>
              )}
              <p className="hint">
                The module comes from the{" "}
                <Link href={`/app/projects/${projectId}/design?revision=${revisionNumber}`} className="link">
                  roof layout
                </Link>
                , which has {props.layoutModules} module{props.layoutModules === 1 ? "" : "s"}.
              </p>
            </div>

            <div>
              <h2 className="section-title">Inverter</h2>
              <div className="mt-2 flex flex-wrap items-end gap-3">
                <div className="min-w-0 flex-1">
                  <span className="field-label">Model</span>
                  <button type="button" onClick={() => setPicking(!picking)} className="input text-left">
                    {inverter ? inverter.label : <span className="text-slate-400">Choose from the catalogue</span>}
                  </button>
                </div>
                <label className="w-28">
                  <span className="field-label">How many</span>
                  <input type="number" min={1} max={100} required value={count} onChange={(e) => setCount(e.target.value)} className="input" />
                </label>
              </div>
              {picking && (
                <InverterPicker
                  onClose={() => setPicking(false)}
                  onPick={(i) => {
                    setInverter(i);
                    setPicking(false);
                  }}
                />
              )}
            </div>

            <div>
              <h2 className="section-title">Strings on each MPPT</h2>
              <p className="hint">The same layout is used on every inverter.</p>
              <div className="mt-2 space-y-2">
                {rows.map((r, i) => (
                  <div key={r.mppt} className="flex items-end gap-3">
                    <span className="w-16 pb-2 text-sm font-medium text-slate-700">MPPT {r.mppt}</span>
                    <label className="flex-1">
                      <span className="field-label">Modules per string</span>
                      <input type="number" min={1} max={100} required value={r.modules_per_string} onChange={(e) => setRow(i, { modules_per_string: e.target.value })} className="input" />
                    </label>
                    <label className="flex-1">
                      <span className="field-label">Parallel strings</span>
                      <input type="number" min={1} max={20} required value={r.strings} onChange={(e) => setRow(i, { strings: e.target.value })} className="input" />
                    </label>
                    <button
                      type="button"
                      disabled={rows.length === 1}
                      onClick={() => setRows(rows.filter((_, j) => j !== i).map((x, j) => ({ ...x, mppt: j + 1 })))}
                      aria-label={`Remove MPPT ${r.mppt}`}
                      className="mb-0.5 rounded-lg p-2 text-slate-400 hover:bg-slate-100 hover:text-red-600 disabled:opacity-30"
                    >
                      <Icon name="trash" className="h-4 w-4" />
                    </button>
                  </div>
                ))}
              </div>
              <div className="mt-2 flex items-center justify-between">
                <button
                  type="button"
                  disabled={rows.length >= 32}
                  onClick={() => setRows([...rows, { mppt: rows.length + 1, modules_per_string: rows[rows.length - 1]?.modules_per_string ?? "", strings: "1" }])}
                  className="btn btn-ghost btn-sm"
                >
                  <Icon name="plus" className="h-4 w-4" /> Add MPPT
                </button>
                <span className={`text-xs ${wired === props.layoutModules ? "text-emerald-700" : "text-amber-700"}`}>
                  {wired} module{wired === 1 ? "" : "s"} wired of {props.layoutModules} on the roof
                </span>
              </div>
            </div>

            <div>
              <h2 className="section-title">Site temperatures</h2>
              <p className="hint">Cell temperatures for this site. Nothing is assumed: leave a box blank if you don&apos;t know it, and the voltage or current checks that need it will show as missing data.</p>
              <div className="mt-2 grid gap-3 sm:grid-cols-2">
                <label>
                  <span className="field-label">Minimum cell temperature (°C)</span>
                  <input type="number" step="0.1" min={-60} max={110} value={tmin} onChange={(e) => setTmin(e.target.value)} placeholder="e.g. record low ambient" className="input" />
                </label>
                <label>
                  <span className="field-label">Maximum cell temperature (°C)</span>
                  <input type="number" step="0.1" min={-60} max={110} value={tmax} onChange={(e) => setTmax(e.target.value)} placeholder="e.g. hottest day on the roof" className="input" />
                </label>
              </div>
              <label className="mt-3 block">
                <span className="field-label">Where these come from (optional)</span>
                <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder="e.g. IMD record low for the city, +35 °C over ambient" className="input" />
              </label>
            </div>

            {error && <p className="alert-error">{error}</p>}
            <button type="submit" disabled={busy || !props.moduleName} className="btn btn-primary">
              <Icon name="bolt" className="h-4 w-4" />
              {busy ? "Checking…" : "Run string check"}
            </button>
          </form>
        )}

        {run ? (
          <RunResult key={run.id} run={run} />
        ) : (
          <div className="card card-body text-sm text-slate-500">No check has been run for this project yet.</div>
        )}
      </div>

      <aside className="card h-fit" aria-label="Check history">
        <div className="card-body">
          <h2 className="section-title">History</h2>
          <p className="hint">Every run is kept and cannot be changed.</p>
          {runs.length === 0 ? (
            <p className="mt-3 text-sm text-slate-500">No runs yet.</p>
          ) : (
            <ul className="mt-3 space-y-1">
              {runs.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onClick={() => open(r.id)}
                    className={`w-full rounded-lg px-2 py-2 text-left hover:bg-slate-50 ${run?.id === r.id ? "bg-brand-soft/40 ring-1 ring-brand/30" : ""}`}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <Badge status={r.status} label={STATUS_LABEL[r.status]} />
                      <span className="text-[11px] text-slate-400">Rev {r.revision_number}</span>
                    </span>
                    <span className="mt-1 block truncate text-xs text-slate-600">{r.inverter_name}</span>
                    <span className="block text-[11px] text-slate-400">
                      {when(r.created_at)}
                      {r.created_by_name && ` · ${r.created_by_name}`}
                      {r.origin === "batch" && " · batch re-run"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </aside>
    </div>
  );
}

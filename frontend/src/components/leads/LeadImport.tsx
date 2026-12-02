"use client";

import Link from "next/link";
import { useState } from "react";

import { apiPost, describeError } from "@/lib/client";
import { type ImportResult, SOURCE_LABEL, SOURCES, type Source } from "@/lib/leads";

const MAX_BYTES = 2_000_000;

/** Upload a CSV, check it, then add the leads. Nothing is saved until "Add N leads". */
export default function LeadImport() {
  const [csv, setCsv] = useState<string | null>(null);
  const [fileName, setFileName] = useState("");
  const [source, setSource] = useState<Source>("advertisement");
  const [check, setCheck] = useState<ImportResult | null>(null);
  const [done, setDone] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(text: string, src: Source, dryRun: boolean) {
    setBusy(true);
    setError(null);
    const res = await apiPost<ImportResult>("/leads/import", { csv: text, dry_run: dryRun, source: src });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    if (dryRun) setCheck(res.data);
    else setDone(res.data);
  }

  async function pick(file: File | undefined) {
    setCheck(null);
    setDone(null);
    setError(null);
    if (!file) return;
    if (file.size > MAX_BYTES) return setError("The file is larger than 2 MB. Split it into smaller files.");
    const text = await file.text();
    setFileName(file.name);
    setCsv(text);
    await run(text, source, true);
  }

  if (done) {
    return (
      <div className="card card-body space-y-3">
        <p className="alert-success">
          Added {done.created} lead{done.created === 1 ? "" : "s"}.
          {done.duplicates > 0 && ` ${done.duplicates} already open lead${done.duplicates === 1 ? " was" : "s were"} skipped.`}
        </p>
        <div className="flex gap-2">
          <Link href="/app/leads?stage=new&sort=newest" className="btn btn-primary">See the new leads</Link>
          <button type="button" className="btn btn-secondary" onClick={() => { setDone(null); setCheck(null); setCsv(null); }}>
            Import another file
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <section className="card card-body space-y-4">
        <p className="text-sm text-slate-600">
          Save your spreadsheet as <strong>CSV</strong> (in Excel: File → Save As → CSV UTF-8). The first row must name the columns. We recognise
          name, mobile/phone, email, address, city, state, pincode, company, monthly bill, units, system size (kW), budget/value, source,
          priority and remarks/notes. Other columns are ignored.
        </p>
        <div className="flex flex-wrap items-end gap-4">
          <label className="field-label">
            CSV file
            <input type="file" accept=".csv,text/csv" disabled={busy} onChange={(e) => void pick(e.target.files?.[0])} className="input" />
          </label>
          <label className="field-label">
            Source when the file has none
            <select
              value={source}
              disabled={busy}
              onChange={(e) => {
                const s = e.target.value as Source;
                setSource(s);
                if (csv) void run(csv, s, true);
              }}
              className="input"
            >
              {SOURCES.filter((s) => s !== "web_form").map((s) => (
                <option key={s} value={s}>{SOURCE_LABEL[s]}</option>
              ))}
            </select>
          </label>
        </div>
      </section>

      {error && <p role="alert" className="alert-error">{error}</p>}
      {busy && <p className="text-sm text-slate-500">Checking…</p>}

      {check && (
        <section className="card card-body space-y-3 text-sm">
          <h2 className="section-title">{fileName}</h2>
          <ul className="grid gap-2 sm:grid-cols-4">
            <li className="rounded-lg bg-slate-50 p-3">Rows<p className="text-xl font-semibold tabular-nums">{check.rows}</p></li>
            <li className="rounded-lg bg-emerald-50 p-3 text-emerald-800">Ready to add<p className="text-xl font-semibold tabular-nums">{check.valid}</p></li>
            <li className="rounded-lg bg-amber-50 p-3 text-amber-800">Already leads (skipped)<p className="text-xl font-semibold tabular-nums">{check.duplicates}</p></li>
            <li className="rounded-lg bg-red-50 p-3 text-red-800">With problems<p className="text-xl font-semibold tabular-nums">{check.errors.length}</p></li>
          </ul>
          <p className="text-slate-500">Columns found: {check.columns.join(", ").replaceAll("_", " ")}</p>
          {check.errors.length > 0 && (
            <details open={check.errors.length <= 10}>
              <summary className="cursor-pointer font-medium text-slate-700">Rows that will be left out</summary>
              <ul className="mt-2 max-h-64 space-y-0.5 overflow-y-auto">
                {check.errors.map((e) => (
                  <li key={e.row}>
                    Line {e.row}: {e.message.replaceAll("_", " ")}
                  </li>
                ))}
              </ul>
            </details>
          )}
          <button type="button" disabled={busy || check.valid === 0 || !csv} className="btn btn-primary" onClick={() => csv && run(csv, source, false)}>
            Add {check.valid} lead{check.valid === 1 ? "" : "s"}
          </button>
        </section>
      )}
    </div>
  );
}

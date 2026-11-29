"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ImportStatusBadge, RowStatusBadge } from "@/components/imports/ImportStatusBadge";
import { apiGet, apiPost, describeError } from "@/lib/client";
import type { ImportJob, ImportRow, ImportRowPage, RowStatus } from "@/lib/imports";

type Tab = "all" | RowStatus;
type Props = { job: ImportJob; initial: ImportRowPage };

export default function ImportReview({ job, initial }: Props) {
  const router = useRouter();
  const [tab, setTab] = useState<Tab>("all");
  const [rows, setRows] = useState<ImportRow[]>(initial.items);
  const [after, setAfter] = useState<number | null>(initial.next_after);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const tabs: { key: Tab; label: string; count: number }[] = [
    { key: "all", label: "All rows", count: job.total_rows },
    ...(job.status === "published" ? [{ key: "created" as Tab, label: "Created", count: job.created_rows }] : []),
    ...(job.status === "previewed" ? [{ key: "valid" as Tab, label: "Ready", count: job.valid_rows }] : []),
    { key: "error", label: "Needs fixing", count: job.error_rows },
    { key: "duplicate", label: "Already exist", count: job.duplicate_rows },
  ];

  async function load(next: Tab, from: number | null) {
    setBusy(true);
    setError(null);
    const params = new URLSearchParams({ limit: "100" });
    if (next !== "all") params.set("status", next);
    if (from !== null) params.set("after", String(from));
    const res = await apiGet<ImportRowPage>(`/catalogue/imports/${job.id}/rows?${params}`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setRows((prev) => (from === null ? res.data.items : [...prev, ...res.data.items]));
    setAfter(res.data.next_after);
  }

  function choose(next: Tab) {
    setTab(next);
    void load(next, null);
  }

  async function act(action: "publish" | "cancel") {
    setBusy(true);
    setError(null);
    const res = await apiPost<ImportJob>(`/catalogue/imports/${job.id}/${action}`);
    setBusy(false);
    setConfirming(false);
    if (!res.ok) return setError(describeError(res.error));
    router.refresh(); // the page re-renders with the new status and rows

  }

  return (
    <section className="mt-6">
      <div className="flex flex-wrap items-center gap-3">
        <ImportStatusBadge status={job.status} />
        <p className="text-sm text-slate-600">
          {job.total_rows} rows read
          {job.status === "published" && `, ${job.created_rows} products created as drafts`}
        </p>
      </div>

      {job.status === "failed" && (
        <div role="alert" className="mt-4 rounded-md border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          <p className="font-medium">This file could not be imported.</p>
          <p className="mt-1">{job.error}</p>
          <p className="mt-2">Fix the file and upload it again. The template shows the column names.</p>
        </div>
      )}

      {job.status === "previewed" && (
        <div className="mt-4 rounded-md border border-slate-200 bg-slate-50 p-4 text-sm">
          {job.valid_rows > 0 ? (
            <p>
              <strong>{job.valid_rows}</strong> {job.valid_rows === 1 ? "product is" : "products are"} ready. Importing creates them as
              drafts, all at once, and they still need review before designs can use them.
              {job.error_rows + job.duplicate_rows > 0 &&
                ` Rows that need fixing (${job.error_rows}) or already exist (${job.duplicate_rows}) are skipped.`}
            </p>
          ) : (
            <p>No rows are ready to import. Fix the rows below and upload the file again.</p>
          )}
          <div className="mt-3 flex flex-wrap gap-2">
            {job.valid_rows > 0 &&
              (confirming ? (
                <>
                  <button type="button" disabled={busy} onClick={() => act("publish")} className="rounded-md bg-brand px-3 py-2 font-medium text-white hover:opacity-90 disabled:opacity-50">
                    {busy ? "Importing…" : `Yes, create ${job.valid_rows} draft${job.valid_rows === 1 ? "" : "s"}`}
                  </button>
                  <button type="button" disabled={busy} onClick={() => setConfirming(false)} className="rounded-md border border-slate-300 px-3 py-2 hover:bg-white">
                    Back
                  </button>
                </>
              ) : (
                <button type="button" disabled={busy} onClick={() => setConfirming(true)} className="rounded-md bg-brand px-3 py-2 font-medium text-white hover:opacity-90 disabled:opacity-50">
                  Import {job.valid_rows} product{job.valid_rows === 1 ? "" : "s"}
                </button>
              ))}
            {!confirming && (
              <button type="button" disabled={busy} onClick={() => act("cancel")} className="rounded-md border border-slate-300 px-3 py-2 hover:bg-white disabled:opacity-50">
                Cancel import
              </button>
            )}
          </div>
        </div>
      )}

      {error && (
        <p role="alert" className="mt-3 text-sm text-red-700">
          {error}
        </p>
      )}

      {job.total_rows > 0 && (
        <>
          <div className="mt-6 flex flex-wrap gap-2" role="tablist" aria-label="Filter rows">
            {tabs.map((t) => (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={tab === t.key}
                onClick={() => choose(t.key)}
                className={`rounded-full border px-3 py-1 text-sm ${tab === t.key ? "border-brand bg-brand text-white" : "border-slate-300 hover:bg-slate-50"}`}
              >
                {t.label} ({t.count})
              </button>
            ))}
          </div>
          <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  <th scope="col" className="px-3 py-2 font-medium">Row</th>
                  <th scope="col" className="px-3 py-2 font-medium">Status</th>
                  <th scope="col" className="px-3 py-2 font-medium">Product</th>
                  <th scope="col" className="px-3 py-2 font-medium">Category</th>
                  <th scope="col" className="px-3 py-2 font-medium">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {rows.map((r) => (
                  <tr key={r.row_number} className="align-top">
                    <td className="px-3 py-2 tabular-nums text-slate-500">{r.row_number}</td>
                    <td className="px-3 py-2">
                      <RowStatusBadge status={r.status} />
                    </td>
                    <td className="px-3 py-2">
                      {r.product_id ? (
                        <Link href={`/app/catalogue/${r.product_id}`} className="font-medium text-brand hover:underline">
                          {r.raw.model}
                        </Link>
                      ) : (
                        <span className="font-medium">{r.raw.model || <em className="text-slate-400">no model</em>}</span>
                      )}
                      <p className="text-slate-500">
                        {[r.raw.manufacturer, r.raw.mpn].filter(Boolean).join(" · ")}
                      </p>
                    </td>
                    <td className="px-3 py-2 text-slate-600">{r.raw.category}</td>
                    <td className="px-3 py-2">
                      {r.errors.length > 0 && (
                        <ul className="list-disc pl-4 text-red-700">
                          {r.errors.map((e) => (
                            <li key={e}>{e}</li>
                          ))}
                        </ul>
                      )}
                      {r.duplicate_of_product_id && (
                        <Link href={`/app/catalogue/${r.duplicate_of_product_id}`} className="text-brand hover:underline">
                          See the existing product
                        </Link>
                      )}
                      {r.duplicate_of_row !== null && <span className="text-slate-600">Same product as row {r.duplicate_of_row}</span>}
                      {(r.status === "valid" || r.status === "created") && (
                        <span className="text-slate-600">
                          {r.spec_fields} specification value{r.spec_fields === 1 ? "" : "s"}
                          {r.new_manufacturer && " · new manufacturer will be added"}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-3 py-4 text-slate-500">
                      No rows here.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {after !== null && (
            <button type="button" disabled={busy} onClick={() => load(tab, after)} className="mt-3 rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50">
              {busy ? "Loading…" : "Show more rows"}
            </button>
          )}
        </>
      )}
    </section>
  );
}

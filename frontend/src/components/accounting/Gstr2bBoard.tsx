"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { type Gstr2bDoc, type Gstr2bRecon, moneyAlways } from "@/lib/accounting";
import { apiPost, describeError } from "@/lib/client";

const STATUS: Record<Gstr2bDoc["status"], [string, string]> = {
  matched: ["Matched", "bg-emerald-50 text-emerald-800 ring-emerald-300"],
  mismatch: ["Amounts differ", "bg-amber-50 text-amber-800 ring-amber-300"],
  missing_in_books: ["Not in books", "bg-red-50 text-red-800 ring-red-300"],
  note: ["Note", "bg-slate-100 text-slate-700 ring-slate-300"],
};

export default function Gstr2bBoard({ recon }: { recon: Gstr2bRecon }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | Gstr2bDoc["status"]>("all");

  async function upload(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    let body: unknown;
    try {
      body = JSON.parse(await f.text());
    } catch {
      return setError("This file is not JSON. Download GSTR-2B from the GST portal as JSON.");
    }
    setBusy(true);
    const r = await apiPost<Gstr2bRecon>(`/accounting/gst/gstr2b/${recon.period}/import`, body);
    setBusy(false);
    if (r.ok) {
      setError(null);
      router.refresh();
    } else setError(describeError(r.error));
  }
  async function act(d: Gstr2bDoc, action: Gstr2bDoc["ims_action"]) {
    let reason: string | null = null;
    if (action === "rejected") {
      reason = window.prompt(`Why reject ${d.doc_number}?`);
      if (!reason?.trim()) return;
    }
    setBusy(true);
    const r = await apiPost<Gstr2bDoc>(`/accounting/gst/gstr2b/documents/${d.id}/action`, { action, reason });
    setBusy(false);
    if (r.ok) router.refresh();
    else setError(describeError(r.error));
  }
  const docs = recon.documents.filter((d) => filter === "all" || d.status === filter);
  const heads: ["igst" | "cgst" | "sgst", string][] = [
    ["igst", "IGST"],
    ["cgst", "CGST"],
    ["sgst", "SGST"],
  ];
  return (
    <div className="space-y-4">
      <div className="card card-body flex flex-wrap items-center gap-3 text-sm">
        <label className="btn btn-primary cursor-pointer">
          {busy ? "Working…" : recon.imported ? "Upload again" : "Upload GSTR-2B JSON"}
          <input type="file" accept="application/json,.json" className="sr-only" disabled={busy} onChange={upload} />
        </label>
        <span className="text-slate-600">Download the month&apos;s GSTR-2B from the GST portal as JSON and upload it here. Uploading again keeps your IMS actions.</span>
      </div>
      {error && <p className="alert-error">{error}</p>}
      {recon.imported && (
        <>
          <div className="card overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Input credit</th>
                  {heads.map(([, l]) => (
                    <th key={l} className="text-right">
                      {l}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>In GSTR-2B, not rejected</td>
                  {heads.map(([k]) => (
                    <td key={k} className="text-right tabular-nums">
                      {moneyAlways(recon.itc_2b[k])}
                    </td>
                  ))}
                </tr>
                <tr>
                  <td>Claimed in your books</td>
                  {heads.map(([k]) => (
                    <td key={k} className={`text-right tabular-nums ${Number(recon.itc_books[k]) > Number(recon.itc_2b[k]) ? "font-semibold text-red-700" : ""}`}>
                      {moneyAlways(recon.itc_books[k])}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
          <p className="hint">From July 2026 the portal limits GSTR-3B credit to what GSTR-2B allows. Credit in red is more than your suppliers have reported.</p>
          <div className="flex flex-wrap gap-1 text-sm">
            {(["all", "matched", "mismatch", "missing_in_books", "note"] as const).map((f) => (
              <button key={f} type="button" onClick={() => setFilter(f)} className={`rounded-lg border px-3 py-1.5 ${filter === f ? "border-brand bg-brand-soft text-brand-dark" : "border-slate-300 text-slate-600"}`}>
                {f === "all" ? "All" : STATUS[f][0]} ({f === "all" ? recon.documents.length : (recon.counts[f] ?? 0)})
              </button>
            ))}
          </div>
          <div className="card overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Supplier</th>
                  <th>Document</th>
                  <th className="text-right">Taxable</th>
                  <th className="text-right">Tax</th>
                  <th>Match</th>
                  <th>IMS</th>
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id}>
                    <td className="text-sm">
                      {d.supplier_name ?? ""}
                      <span className="block font-mono text-xs text-slate-500">{d.supplier_gstin}</span>
                    </td>
                    <td className="text-sm">
                      <span className="font-mono">{d.doc_number}</span>
                      <span className="block text-xs text-slate-500">
                        {d.doc_date}
                        {d.doc_type !== "invoice" && ` · ${d.doc_type.replace("_", " ")}`}
                        {!d.itc_available && " · no credit"}
                        {d.reverse_charge && " · reverse charge"}
                      </span>
                    </td>
                    <td className="text-right tabular-nums">{moneyAlways(d.taxable)}</td>
                    <td className="text-right tabular-nums">{moneyAlways(Number(d.igst) + Number(d.cgst) + Number(d.sgst))}</td>
                    <td className="text-sm">
                      <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${STATUS[d.status][1]}`}>{STATUS[d.status][0]}</span>
                      {d.bill_number && <span className="block font-mono text-xs text-slate-500">{d.bill_number}</span>}
                      {Object.entries(d.differences).map(([k, v]) => (
                        <span key={k} className="block text-xs text-amber-800">
                          {k} {Number(v) > 0 ? "+" : ""}
                          {moneyAlways(v)}
                        </span>
                      ))}
                    </td>
                    <td className="whitespace-nowrap text-sm">
                      <select className="input py-1 text-sm" aria-label="IMS action" value={d.ims_action} disabled={busy} onChange={(e) => act(d, e.target.value as Gstr2bDoc["ims_action"])}>
                        <option value="pending">Pending</option>
                        <option value="accepted">Accept</option>
                        <option value="rejected">Reject</option>
                      </select>
                      {d.ims_reason && <span className="block text-xs text-slate-500">{d.ims_reason}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {recon.missing_in_2b.length > 0 && (
            <section className="space-y-2">
              <h2 className="section-title">In your books, not in GSTR-2B</h2>
              <p className="hint">Bills with input credit claimed whose supplier has not reported them yet. Ask the supplier to file, or hold the credit.</p>
              <div className="card overflow-x-auto">
                <table className="data-table">
                  <tbody>
                    {recon.missing_in_2b.map((b) => (
                      <tr key={b.bill_id}>
                        <td className="font-mono text-sm">{b.number}</td>
                        <td>
                          {b.supplier_name}
                          <span className="block font-mono text-xs text-slate-500">{b.supplier_gstin}</span>
                        </td>
                        <td className="font-mono text-sm">{b.supplier_invoice_number}</td>
                        <td>{b.bill_date}</td>
                        <td className="text-right tabular-nums">{moneyAlways(Number(b.igst) + Number(b.cgst) + Number(b.sgst))}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}

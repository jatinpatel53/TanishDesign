"use client";

import { useState } from "react";

import Icon from "@/components/ui/Icon";
import { type AdjustmentNote, GST_RATES, NOTE_REASONS, type NoteReason, moneyAlways, today } from "@/lib/accounting";
import { apiPost, describeError } from "@/lib/client";

type LineDraft = { description: string; hsn_sac: string; taxable_value: string; gst_rate: string };

/** Credit note against an invoice (kind "credit") or debit note against a bill ("debit"). */
export default function NoteForm({
  kind,
  documentId,
  documentNumber,
  withGst,
  intra,
  onDone,
  onClose,
}: {
  kind: "credit" | "debit";
  documentId: string;
  documentNumber: string;
  withGst: boolean;
  intra: boolean;
  onDone: (n: AdjustmentNote) => void;
  onClose: () => void;
}) {
  const blank = (): LineDraft => ({ description: "", hsn_sac: "", taxable_value: "", gst_rate: withGst ? "18" : "0" });
  const [date, setDate] = useState(today());
  const [reason, setReason] = useState<NoteReason>(kind === "credit" ? "discount" : "return");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<LineDraft[]>([blank()]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const setLine = (i: number, k: keyof LineDraft, v: string) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)));
  const base = lines.reduce((s, l) => s + (Number(l.taxable_value) || 0), 0);
  const tax = lines.reduce((s, l) => s + ((Number(l.taxable_value) || 0) * (Number(l.gst_rate) || 0)) / 100, 0);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const r = await apiPost<AdjustmentNote>("/accounting/notes", {
      kind,
      document_id: documentId,
      note_date: date,
      reason,
      notes: notes.trim() || null,
      lines: lines.map((l) => ({
        description: l.description.trim(),
        hsn_sac: l.hsn_sac.trim() || null,
        taxable_value: l.taxable_value,
        gst_rate: l.gst_rate,
      })),
    });
    setBusy(false);
    if (r.ok) onDone(r.data);
    else setError(describeError(r.error));
  }
  return (
    <form onSubmit={submit} className="card card-body space-y-3">
      <h2 className="section-title">
        {kind === "credit" ? "Credit note" : "Debit note"} against {documentNumber}
      </h2>
      <p className="hint">
        {kind === "credit"
          ? "Reduces the sale and its output GST. Whatever is more than the invoice's unpaid balance stays on the customer's account."
          : "Reduces the purchase and, where input credit was claimed, the input GST. Whatever is more than the bill's unpaid balance stays on the supplier's account."}{" "}
        {withGst && (intra ? "GST is split CGST and SGST, as on the original." : "GST is IGST, as on the original.")}
      </p>
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="field">
          <span className="label">Date</span>
          <input className="input" type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
        </label>
        <label className="field">
          <span className="label">Reason</span>
          <select className="input" value={reason} onChange={(e) => setReason(e.target.value as NoteReason)}>
            {NOTE_REASONS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="label">Notes</span>
          <input className="input" maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </label>
      </div>
      <div className="overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Description</th>
              <th>HSN/SAC</th>
              <th>Value before GST (₹)</th>
              <th>GST %</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={i}>
                <td>
                  <input className="input" required aria-label="Description" value={l.description} onChange={(e) => setLine(i, "description", e.target.value)} />
                </td>
                <td>
                  <input className="input w-24 font-mono" aria-label="HSN or SAC" value={l.hsn_sac} onChange={(e) => setLine(i, "hsn_sac", e.target.value)} />
                </td>
                <td>
                  <input className="input w-32" inputMode="decimal" required aria-label="Value before GST" value={l.taxable_value} onChange={(e) => setLine(i, "taxable_value", e.target.value)} />
                </td>
                <td>
                  <select className="input w-20" aria-label="GST rate" value={l.gst_rate} disabled={!withGst && kind === "credit"} onChange={(e) => setLine(i, "gst_rate", e.target.value)}>
                    {GST_RATES.map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  {lines.length > 1 && (
                    <button type="button" className="btn btn-ghost btn-sm" aria-label="Remove line" onClick={() => setLines(lines.filter((_, j) => j !== i))}>
                      <Icon name="close" className="h-4 w-4" />
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines([...lines, blank()])}>
          <Icon name="plus" className="h-4 w-4" /> Add line
        </button>
        <span className="tabular-nums text-slate-600">
          Value {moneyAlways(base)} · GST {moneyAlways(tax)} · Total ₹ {moneyAlways(base + tax)}
        </span>
      </div>
      {error && <p className="alert-error">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary" disabled={busy}>
          {busy ? "Posting…" : `Post ${kind} note`}
        </button>
        <button type="button" className="btn btn-ghost" onClick={onClose}>
          Close
        </button>
      </div>
    </form>
  );
}

export function NotesTable({ notes, onCancel }: { notes: AdjustmentNote[]; onCancel?: (n: AdjustmentNote) => void }) {
  if (!notes.length) return null;
  return (
    <div className="card overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Number</th>
            <th>Against</th>
            <th>Reason</th>
            <th className="text-right">Total</th>
            <th className="text-right">Set against</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {notes.map((n) => (
            <tr key={n.id} className={n.status === "cancelled" ? "text-slate-400 line-through" : ""}>
              <td className="whitespace-nowrap">{n.note_date}</td>
              <td className="font-mono text-sm">{n.number}</td>
              <td className="text-sm">
                {n.party_name}
                <span className="block font-mono text-xs text-slate-500">{n.document_number}</span>
              </td>
              <td>{NOTE_REASONS.find(([v]) => v === n.reason)?.[1]}</td>
              <td className="text-right tabular-nums">{moneyAlways(n.total)}</td>
              <td className="text-right tabular-nums">{moneyAlways(n.applied)}</td>
              <td className="text-right">
                {onCancel && n.status === "posted" && (
                  <button type="button" className="btn btn-ghost btn-sm text-red-700" onClick={() => onCancel(n)}>
                    Cancel
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export async function cancelNote(n: AdjustmentNote): Promise<string | null> {
  const reason = window.prompt(`Why cancel ${n.number}?`);
  if (!reason || reason.trim().length < 3) return null;
  const r = await apiPost<AdjustmentNote>(`/accounting/notes/${n.id}/cancel`, { reason: reason.trim() });
  return r.ok ? null : describeError(r.error);
}

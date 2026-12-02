"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiCall, apiPost, describeError } from "@/lib/client";
import { GST_RATES, type SupplierRfqDetail, inr, pct, qty } from "@/lib/market";

type Row = { include: boolean; unit_price: string; gst_rate_bps: string };

/** The supplier's private answer to a quote request. Lines left out are simply not quoted. */
export default function ProposalForm({ rfq, canSell }: { rfq: SupplierRfqDetail; canSell: boolean }) {
  const router = useRouter();
  const mine = rfq.my_proposal;
  const priced = new Map(mine?.lines.map((l) => [l.rfq_line_id, l]) ?? []);
  const [rows, setRows] = useState<Record<string, Row>>(() =>
    Object.fromEntries(
      rfq.lines.map((l) => {
        const p = priced.get(l.id);
        return [l.id, { include: !mine || !!p, unit_price: p?.unit_price ?? "", gst_rate_bps: String(p?.gst_rate_bps ?? 1800) }];
      }),
    ),
  );
  const [validUntil, setValidUntil] = useState(() => mine?.valid_until ?? new Date(Date.now() + 14 * 864e5).toISOString().slice(0, 10));
  const [lead, setLead] = useState(mine?.lead_time_days === null || mine?.lead_time_days === undefined ? "" : String(mine.lead_time_days));
  const [note, setNote] = useState(mine?.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const editable = canSell && rfq.open_for_proposals && (!mine || mine.status === "submitted" || mine.status === "withdrawn");
  const set = (id: string, patch: Partial<Row>) => setRows({ ...rows, [id]: { ...rows[id], ...patch } });
  const total = rfq.lines.reduce((s, l) => {
    const r = rows[l.id];
    return r.include && r.unit_price ? s + Number(r.unit_price) * Number(l.quantity) : s;
  }, 0);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const lines = rfq.lines
      .filter((l) => rows[l.id].include)
      .map((l) => ({ rfq_line_id: l.id, unit_price: rows[l.id].unit_price.trim(), gst_rate_bps: Number(rows[l.id].gst_rate_bps) }));
    if (lines.length === 0) return setError("Quote at least one line.");
    setBusy(true);
    const res = await apiCall("PUT", `/market/supplier/rfqs/${rfq.id}/proposal`, {
      valid_until: validUntil,
      lead_time_days: lead.trim() ? Number(lead) : null,
      note: note.trim() || null,
      lines,
    });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setError(null);
    setNotice(mine ? "Your proposal was updated." : "Your proposal was sent.");
    router.refresh();
  }

  async function withdraw() {
    setBusy(true);
    const res = await apiPost(`/market/supplier/rfqs/${rfq.id}/proposal/withdraw`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setNotice("Withdrawn. You can send a new proposal while the request is open.");
    router.refresh();
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      {error && <p role="alert" className="alert-error">{error}</p>}
      {notice && <p role="status" className="alert-success">{notice}</p>}
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Quote</th>
              <th>Product</th>
              <th className="text-right">Quantity</th>
              <th className="text-right">Your price per unit (₹, before GST)</th>
              <th>GST</th>
              <th className="text-right">Line total</th>
            </tr>
          </thead>
          <tbody>
            {rfq.lines.map((l) => {
              const r = rows[l.id];
              return (
                <tr key={l.id}>
                  <td>
                    <input type="checkbox" aria-label={`Quote ${l.product.description}`} checked={r.include} disabled={!editable} onChange={(e) => set(l.id, { include: e.target.checked })} />
                  </td>
                  <td>
                    <span className="font-medium text-slate-900">{l.product.description}</span>
                    {l.note && <span className="block text-xs text-slate-500">{l.note}</span>}
                  </td>
                  <td className="text-right tabular-nums">{qty(l.quantity)}</td>
                  <td className="text-right">
                    <input
                      aria-label="Price per unit"
                      inputMode="decimal"
                      required={r.include}
                      disabled={!editable || !r.include}
                      value={r.unit_price}
                      onChange={(e) => set(l.id, { unit_price: e.target.value })}
                      className="input w-32 text-right"
                    />
                  </td>
                  <td>
                    <select aria-label="GST rate" disabled={!editable || !r.include} value={r.gst_rate_bps} onChange={(e) => set(l.id, { gst_rate_bps: e.target.value })} className="input w-24">
                      {GST_RATES.map((g) => (
                        <option key={g} value={g}>{pct(g)}</option>
                      ))}
                    </select>
                  </td>
                  <td className="text-right tabular-nums">{r.include && r.unit_price ? inr(Number(r.unit_price) * Number(l.quantity)) : "—"}</td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr>
              <td colSpan={5} className="text-right font-medium">Total before GST</td>
              <td className="text-right font-semibold tabular-nums">{inr(total)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <fieldset disabled={!editable || busy} className="card card-body grid gap-4 sm:grid-cols-3">
        <label className="field-label">
          Valid until
          <input type="date" required value={validUntil} onChange={(e) => setValidUntil(e.target.value)} className="input" />
        </label>
        <label className="field-label">
          Dispatch in (days)
          <input type="number" min={0} max={365} value={lead} onChange={(e) => setLead(e.target.value)} className="input" />
        </label>
        <label className="field-label sm:col-span-3">
          Note to the buyer (optional)
          <textarea rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} className="input" placeholder="Freight, warranty, payment terms…" />
        </label>
      </fieldset>
      {editable ? (
        <div className="flex flex-wrap gap-2">
          <button type="submit" disabled={busy} className="btn btn-primary">
            {busy ? "Sending…" : mine && mine.status === "submitted" ? "Update proposal" : "Send proposal"}
          </button>
          {mine?.status === "submitted" && (
            <button type="button" disabled={busy} className="btn btn-ghost" onClick={withdraw}>
              Withdraw
            </button>
          )}
        </div>
      ) : (
        <p className="text-sm text-slate-500">
          {mine?.status === "accepted"
            ? "The buyer accepted your proposal. The order appears under Orders once it is paid."
            : mine?.status === "lost"
              ? "The buyer chose another offer."
              : !canSell
                ? "Only owners, admins and sales can send proposals."
                : "This request no longer takes proposals."}
        </p>
      )}
    </form>
  );
}

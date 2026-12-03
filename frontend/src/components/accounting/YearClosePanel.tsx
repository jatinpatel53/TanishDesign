"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { type YearCloseStatus, moneyAlways } from "@/lib/accounting";
import { apiPost, describeError } from "@/lib/client";

export default function YearClosePanel({ status, isOwner }: { status: YearCloseStatus; isOwner: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const last = status.closed[status.closed.length - 1];

  async function close(fy: string) {
    if (!window.confirm(`Close ${fy}? Its income and expenses move to retained earnings and the books are locked to 31 March.`)) return;
    setBusy(true);
    const r = await apiPost<unknown>("/accounting/year-close", { fiscal_year: fy });
    setBusy(false);
    if (!r.ok) return setError(describeError(r.error));
    setError(null);
    setNotice(`${fy} is closed.`);
    router.refresh();
  }
  async function reopen(fy: string) {
    if (!window.confirm(`Reopen ${fy}? The closing entry is reversed and the books are unlocked for that year.`)) return;
    setBusy(true);
    const r = await apiPost<YearCloseStatus>(`/accounting/year-close/${fy}/reopen`);
    setBusy(false);
    if (!r.ok) return setError(describeError(r.error));
    setError(null);
    setNotice(`${fy} is open again.`);
    router.refresh();
  }
  return (
    <div className="space-y-4">
      <div className="card card-body space-y-2 text-sm">
        <p>
          Closing a financial year posts one entry on 31 March that moves every income and expense balance to retained earnings, then locks the books up to that date. Reports for the closed year still show its trading.
        </p>
        <p className="text-slate-500">Books locked to: {status.lock_date ?? "not locked"}</p>
        {status.next_to_close ? (
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => close(status.next_to_close!)}>
            Close {status.next_to_close}
          </button>
        ) : (
          <p className="text-slate-500">No ended year is waiting to be closed.</p>
        )}
      </div>
      {error && <p className="alert-error">{error}</p>}
      {notice && <p className="alert-success">{notice}</p>}
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Year</th>
              <th>Closing entry</th>
              <th className="text-right">Profit moved</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {status.closed.length === 0 && (
              <tr>
                <td colSpan={4} className="text-slate-500">
                  No year closed yet.
                </td>
              </tr>
            )}
            {status.closed.map((c) => (
              <tr key={c.fiscal_year}>
                <td>{c.fiscal_year}</td>
                <td className="font-mono text-sm">{c.journal_number ?? "Nothing to close"}</td>
                <td className="text-right tabular-nums">{moneyAlways(c.profit)}</td>
                <td className="text-right">
                  {isOwner && c === last && (
                    <button type="button" className="btn btn-ghost btn-sm text-red-700" disabled={busy} onClick={() => reopen(c.fiscal_year)}>
                      Reopen
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

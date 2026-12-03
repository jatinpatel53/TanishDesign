"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { type Account, type BankAccountRow, type BankReconciliation, type StatementLine, moneyAlways } from "@/lib/accounting";
import { apiPost, describeError } from "@/lib/client";

type Props = { banks: BankAccountRow[]; current: BankAccountRow; rec: BankReconciliation | null; accounts: Account[]; show: "open" | "all" };

const fmtDate = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN");

export default function BankBoard({ banks, current, rec, accounts, show }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [asOf, setAsOf] = useState(rec?.as_of ?? "");
  const [open, setOpen] = useState<string | null>(null);
  const [choice, setChoice] = useState("");

  const postable = accounts.filter((a) => a.is_active && a.id !== current.id && a.kind !== "receivable" && a.kind !== "payable");
  const go = (p: Record<string, string>) => {
    const q = new URLSearchParams({ account: current.id, show, ...(rec ? { as_of: rec.as_of } : {}), ...p });
    router.push(`/app/accounting/bank?${q}`);
  };

  async function act<T>(p: Promise<{ ok: true; data: T } | { ok: false; error: { code: string; message: string } }>, msg: (d: T) => string) {
    setBusy(true);
    const r = await p;
    setBusy(false);
    if (!r.ok) {
      setNotice(null);
      setError(describeError(r.error));
      return;
    }
    setError(null);
    setNotice(msg(r.data));
    setOpen(null);
    setChoice("");
    router.refresh();
  }

  async function upload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.size > 2_000_000) return setError("The file is larger than 2 MB. Export a shorter period.");
    const csv = await file.text();
    await act(
      apiPost<{ added: number; skipped: number; matched: number; errors: { line: number; message: string }[] }>(`/accounting/bank/${current.id}/import`, { csv, filename: file.name }),
      (d) =>
        `${d.added} transactions added${d.skipped ? `, ${d.skipped} already here` : ""}; ${d.matched} matched to the books.` +
        (d.errors.length ? ` ${d.errors.length} rows skipped (for example line ${d.errors[0].line}: ${d.errors[0].message}).` : ""),
    );
  }

  const candidates = (s: StatementLine) => (rec?.book_lines ?? []).filter((b) => Number(b.amount) === Number(s.amount));

  return (
    <div className="space-y-5">
      <div className="card card-body flex flex-wrap items-end gap-3">
        <label className="block">
          <span className="field-label">Bank account</span>
          <select className="input" value={current.id} onChange={(e) => go({ account: e.target.value })}>
            {banks.map((b) => (
              <option key={b.id} value={b.id}>
                {b.code} {b.name}
                {b.unmatched ? ` (${b.unmatched} to match)` : ""}
              </option>
            ))}
          </select>
        </label>
        <label className="block">
          <span className="field-label">As of</span>
          <input type="date" className="input" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        </label>
        <button type="button" className="btn btn-secondary" disabled={!asOf} onClick={() => go({ as_of: asOf })}>
          Show
        </button>
        <label className="btn btn-primary cursor-pointer">
          Import statement (CSV)
          <input type="file" accept=".csv,text/csv" className="sr-only" disabled={busy} onChange={upload} />
        </label>
        <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => act(apiPost<{ matched: number }>(`/accounting/bank/${current.id}/auto-match`), (d) => `${d.matched} more matched.`)}>
          Match again
        </button>
        <p className="w-full text-xs text-slate-500">
          {current.statement_lines} statement lines{current.last_statement_date ? `, up to ${fmtDate(current.last_statement_date)}` : ""}. Lines are matched automatically when exactly one entry in the books has the same
          amount within a week.
        </p>
      </div>

      {error && (
        <p role="alert" className="alert-error">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="alert-success">
          {notice}
        </p>
      )}

      {rec && (
        <div className="card card-body">
          <h2 className="mb-2 text-base font-semibold text-slate-900">Reconciliation on {fmtDate(rec.as_of)}</h2>
          <table className="w-full max-w-xl text-sm">
            <tbody>
              {(
                [
                  ["Balance in the books", rec.book_balance],
                  ["Less deposits in the books, not yet on the statement", String(0 - Number(rec.deposits_not_on_statement))],
                  ["Add payments in the books, not yet on the statement", rec.payments_not_on_statement],
                  ["Add statement lines not yet in the books", rec.statement_not_in_books],
                ] as [string, string][]
              ).map(([k, v]) => (
                <tr key={k}>
                  <td className="py-1 text-slate-600">{k}</td>
                  <td className="py-1 text-right tabular-nums">{moneyAlways(v)}</td>
                </tr>
              ))}
              <tr className="border-t border-slate-200 font-medium">
                <td className="py-1">Balance the statement should show</td>
                <td className="py-1 text-right tabular-nums">{moneyAlways(rec.expected_statement_balance)}</td>
              </tr>
              <tr>
                <td className="py-1 text-slate-600">Balance on the statement</td>
                <td className="py-1 text-right tabular-nums">{rec.statement_balance === null ? "—" : moneyAlways(rec.statement_balance)}</td>
              </tr>
              {rec.difference !== null && (
                <tr className={Number(rec.difference) === 0 ? "text-emerald-700" : "text-red-700"}>
                  <td className="py-1">{Number(rec.difference) === 0 ? "Reconciled" : "Difference to find"}</td>
                  <td className="py-1 text-right tabular-nums">{moneyAlways(rec.difference)}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      <div className="card overflow-x-auto">
        <div className="flex items-center justify-between px-5 pt-4">
          <h2 className="text-base font-semibold text-slate-900">Statement</h2>
          <button type="button" className="link text-sm" onClick={() => go({ show: show === "open" ? "all" : "open" })}>
            {show === "open" ? "Show matched and ignored too" : "Show only lines to match"}
          </button>
        </div>
        <table className="data-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Description</th>
              <th className="text-right">Amount</th>
              <th>Status</th>
              <th className="text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {(rec?.statement_lines.length ?? 0) === 0 && (
              <tr>
                <td colSpan={5} className="text-slate-500">
                  {show === "open" ? "Nothing to match." : "No statement imported yet."}
                </td>
              </tr>
            )}
            {rec?.statement_lines.map((s) => (
              <tr key={s.id}>
                <td className="whitespace-nowrap">{fmtDate(s.txn_date)}</td>
                <td>
                  {s.description}
                  {s.reference && <span className="block font-mono text-xs text-slate-500">{s.reference}</span>}
                  {open === s.id && (
                    <div className="mt-2 flex flex-wrap items-end gap-2">
                      <select className="input max-w-md" value={choice} onChange={(e) => setChoice(e.target.value)}>
                        <option value="">Choose…</option>
                        <optgroup label="Match to an entry in the books">
                          {candidates(s).map((b) => (
                            <option key={b.journal_line_id} value={`m:${b.journal_line_id}`}>
                              {b.number} · {fmtDate(b.entry_date)} · {b.narration ?? b.description ?? ""}
                            </option>
                          ))}
                        </optgroup>
                        <optgroup label="Or post it to an account">
                          {postable.map((a) => (
                            <option key={a.id} value={`p:${a.id}`}>
                              {a.code} {a.name}
                            </option>
                          ))}
                        </optgroup>
                      </select>
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={busy || !choice}
                        onClick={() =>
                          choice.startsWith("m:")
                            ? act(apiPost<StatementLine>(`/accounting/bank/lines/${s.id}/match`, { journal_line_id: choice.slice(2) }), () => "Matched.")
                            : act(apiPost<StatementLine>(`/accounting/bank/lines/${s.id}/post`, { account_id: choice.slice(2) }), (d) => `Posted as ${d.journal_number} and matched.`)
                        }
                      >
                        Save
                      </button>
                    </div>
                  )}
                </td>
                <td className={`text-right tabular-nums ${Number(s.amount) < 0 ? "text-red-700" : "text-emerald-700"}`}>{moneyAlways(s.amount)}</td>
                <td className="whitespace-nowrap text-sm">
                  {s.status === "matched" ? `Matched ${s.journal_number ?? ""}` : s.status === "ignored" ? "Ignored" : "To match"}
                </td>
                <td className="whitespace-nowrap text-right">
                  {s.status === "unmatched" ? (
                    <>
                      <button
                        type="button"
                        className="link text-sm"
                        onClick={() => {
                          setOpen(open === s.id ? null : s.id);
                          setChoice("");
                        }}
                      >
                        {open === s.id ? "Close" : "Match or post"}
                      </button>
                      <button type="button" className="link ml-3 text-sm" disabled={busy} onClick={() => act(apiPost<StatementLine>(`/accounting/bank/lines/${s.id}/ignore`), () => "Ignored.")}>
                        Ignore
                      </button>
                    </>
                  ) : (
                    <button type="button" className="link text-sm" disabled={busy} onClick={() => act(apiPost<StatementLine>(`/accounting/bank/lines/${s.id}/unmatch`), () => "Back to lines to match.")}>
                      {s.status === "matched" ? "Unmatch" : "Restore"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card overflow-x-auto">
        <h2 className="px-5 pt-4 text-base font-semibold text-slate-900">In the books, not yet on the statement</h2>
        <table className="data-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Entry</th>
              <th>Narration</th>
              <th className="text-right">Amount</th>
            </tr>
          </thead>
          <tbody>
            {(rec?.book_lines.length ?? 0) === 0 && (
              <tr>
                <td colSpan={4} className="text-slate-500">
                  Everything in the books is on the statement.
                </td>
              </tr>
            )}
            {rec?.book_lines.map((b) => (
              <tr key={b.journal_line_id}>
                <td className="whitespace-nowrap">{fmtDate(b.entry_date)}</td>
                <td className="font-mono text-xs">{b.number}</td>
                <td>{b.narration ?? b.description}</td>
                <td className={`text-right tabular-nums ${Number(b.amount) < 0 ? "text-red-700" : "text-emerald-700"}`}>{moneyAlways(b.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

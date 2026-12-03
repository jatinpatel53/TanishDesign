"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { type Account, type DepreciationRun, type FixedAsset, moneyAlways } from "@/lib/accounting";
import { apiCall, apiPost, describeError } from "@/lib/client";

type Props = { assets: FixedAsset[]; runs: DepreciationRun[]; accounts: Account[] };

const EMPTY = {
  code: "",
  name: "",
  account_id: "",
  put_to_use: "",
  cost: "",
  salvage: "",
  method: "slm",
  rate: "",
  opening_depreciation: "",
  notes: "",
};

const fmtDate = (d: string | null) => (d ? new Date(`${d}T00:00:00`).toLocaleDateString("en-IN") : "—");

export default function AssetsBoard({ assets, runs, accounts }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [f, setF] = useState(EMPTY);
  const [through, setThrough] = useState("");
  const [disposing, setDisposing] = useState<string | null>(null);
  const [sale, setSale] = useState({ disposed_on: "", amount: "", account_id: "", reason: "" });

  const faAccounts = accounts.filter((a) => a.type === "asset" && a.group_name === "Fixed assets" && a.system_key !== "accumulated_depreciation" && a.is_active);
  const cashBank = accounts.filter((a) => (a.kind === "bank" || a.kind === "cash") && a.is_active);
  const set = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const latestOpen = runs.find((r) => !r.reversal_journal_id);

  async function act<T>(p: Promise<{ ok: true; data: T } | { ok: false; error: { code: string; message: string } }>, msg: (d: T) => string) {
    setBusy(true);
    const r = await p;
    setBusy(false);
    if (!r.ok) {
      setNotice(null);
      setError(describeError(r.error));
      return false;
    }
    setError(null);
    setNotice(msg(r.data));
    router.refresh();
    return true;
  }

  async function add(e: React.FormEvent) {
    e.preventDefault();
    const ok = await act(
      apiPost<FixedAsset>("/accounting/assets", {
        code: f.code.trim(),
        name: f.name.trim(),
        account_id: f.account_id,
        put_to_use: f.put_to_use,
        cost: f.cost,
        salvage: f.salvage || "0",
        method: f.method,
        rate: f.rate,
        opening_depreciation: f.opening_depreciation || "0",
        notes: f.notes.trim() || null,
      }),
      (a) => `${a.code} ${a.name} added to the register.`,
    );
    if (ok) setF(EMPTY);
  }

  async function dispose(e: React.FormEvent, a: FixedAsset) {
    e.preventDefault();
    const ok = await act(
      apiPost<FixedAsset>(`/accounting/assets/${a.id}/dispose`, {
        disposed_on: sale.disposed_on,
        amount: sale.amount || "0",
        account_id: sale.account_id || null,
        reason: sale.reason.trim() || null,
      }),
      (d) => `${d.code} disposed of. Depreciation to the sale date and the profit or loss on sale are posted.`,
    );
    if (ok) setDisposing(null);
  }

  return (
    <div className="space-y-5">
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

      <div className="card card-body flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0 text-sm text-slate-600">
          <p className="font-medium text-slate-900">Charge depreciation</p>
          <p>For every active asset, by days, up to the date you choose, in one journal entry. Run it at each month or year end.</p>
        </div>
        <div className="flex items-end gap-2">
          <label className="block">
            <span className="field-label">Up to</span>
            <input type="date" className="input" value={through} onChange={(e) => setThrough(e.target.value)} />
          </label>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || !through}
            onClick={() => act(apiPost<DepreciationRun>("/accounting/assets/depreciation", { through }), (r) => `Depreciation of ${moneyAlways(r.amount)} posted on ${r.lines.length} assets.`)}
          >
            Post depreciation
          </button>
        </div>
      </div>

      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Asset</th>
              <th>Account</th>
              <th>In use from</th>
              <th>Method</th>
              <th className="text-right">Cost</th>
              <th className="text-right">Depreciation</th>
              <th className="text-right">Book value</th>
              <th>Up to</th>
              <th className="text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {assets.length === 0 && (
              <tr>
                <td colSpan={9} className="text-slate-500">
                  No assets yet. Add one below.
                </td>
              </tr>
            )}
            {assets.map((a) => (
              <tr key={a.id} className={a.status === "disposed" ? "text-slate-500" : undefined}>
                <td>
                  <span className="font-mono text-xs">{a.code}</span> {a.name}
                  {a.status === "disposed" && (
                    <span className="block text-xs">
                      Disposed {fmtDate(a.disposed_on)} for {moneyAlways(a.disposal_amount ?? "0")}
                    </span>
                  )}
                </td>
                <td className="text-xs">{a.account_name}</td>
                <td className="whitespace-nowrap">{fmtDate(a.put_to_use)}</td>
                <td className="whitespace-nowrap">
                  {a.method.toUpperCase()} {Number(a.rate)}%
                </td>
                <td className="text-right tabular-nums">{moneyAlways(a.cost)}</td>
                <td className="text-right tabular-nums">{moneyAlways(a.accumulated)}</td>
                <td className="text-right tabular-nums">{a.status === "active" ? moneyAlways(a.book_value) : "—"}</td>
                <td className="whitespace-nowrap">{fmtDate(a.depreciated_through)}</td>
                <td className="text-right">
                  {a.status === "active" && (
                    <button
                      type="button"
                      className="link text-sm"
                      onClick={() => {
                        setDisposing(disposing === a.id ? null : a.id);
                        setSale({ disposed_on: "", amount: "", account_id: "", reason: "" });
                      }}
                    >
                      {disposing === a.id ? "Close" : "Sell or scrap"}
                    </button>
                  )}
                  {a.status === "active" && !a.depreciated_through && Number(a.depreciated) === 0 && (
                    <button
                      type="button"
                      className="link ml-3 text-sm text-red-700"
                      disabled={busy}
                      onClick={() => {
                        if (window.confirm(`Delete ${a.code}? Only do this for an asset added by mistake.`))
                          act(apiCall<null>("DELETE", `/accounting/assets/${a.id}`), () => `${a.code} deleted.`);
                      }}
                    >
                      Delete
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {assets
        .filter((a) => a.id === disposing)
        .map((a) => (
          <form key={a.id} onSubmit={(e) => dispose(e, a)} className="card card-body space-y-3">
            <p className="text-sm text-slate-600">
              <span className="font-medium text-slate-900">
                Sell or scrap {a.code} {a.name}.
              </span>{" "}
              Depreciation is charged up to the date, the cost and accumulated depreciation are removed, and the difference from what you received is posted as profit or loss on sale. Enter 0 for an asset scrapped for
              nothing.
            </p>
            <div className="grid gap-3 sm:grid-cols-4">
              <label className="block">
                <span className="field-label">Date</span>
                <input type="date" className="input" required value={sale.disposed_on} onChange={(e) => setSale({ ...sale, disposed_on: e.target.value })} />
              </label>
              <label className="block">
                <span className="field-label">Amount received</span>
                <input className="input" required inputMode="decimal" value={sale.amount} onChange={(e) => setSale({ ...sale, amount: e.target.value })} />
              </label>
              <label className="block">
                <span className="field-label">Received into</span>
                <select className="input" value={sale.account_id} onChange={(e) => setSale({ ...sale, account_id: e.target.value })}>
                  <option value="">—</option>
                  {cashBank.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.code} {x.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="field-label">Reason</span>
                <input className="input" maxLength={300} value={sale.reason} onChange={(e) => setSale({ ...sale, reason: e.target.value })} />
              </label>
            </div>
            <div className="flex justify-end">
              <button type="submit" className="btn btn-primary" disabled={busy}>
                Post disposal
              </button>
            </div>
          </form>
        ))}

      <form onSubmit={add} className="card card-body space-y-3">
        <p className="font-medium text-slate-900">Add an asset</p>
        <div className="grid gap-3 sm:grid-cols-4">
          <label className="block">
            <span className="field-label">Code</span>
            <input className="input font-mono" required maxLength={30} value={f.code} onChange={set("code")} />
          </label>
          <label className="block sm:col-span-2">
            <span className="field-label">Name</span>
            <input className="input" required maxLength={200} value={f.name} onChange={set("name")} />
          </label>
          <label className="block">
            <span className="field-label">Fixed-asset account</span>
            <select className="input" required value={f.account_id} onChange={set("account_id")}>
              <option value="">Choose…</option>
              {faAccounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.code} {a.name}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="field-label">Put to use on</span>
            <input type="date" className="input" required value={f.put_to_use} onChange={set("put_to_use")} />
          </label>
          <label className="block">
            <span className="field-label">Cost</span>
            <input className="input" required inputMode="decimal" value={f.cost} onChange={set("cost")} />
          </label>
          <label className="block">
            <span className="field-label">Salvage value</span>
            <input className="input" inputMode="decimal" placeholder="0" value={f.salvage} onChange={set("salvage")} />
          </label>
          <label className="block">
            <span className="field-label">Method</span>
            <select className="input" value={f.method} onChange={set("method")}>
              <option value="slm">Straight line (SLM)</option>
              <option value="wdv">Written-down value (WDV)</option>
            </select>
          </label>
          <label className="block">
            <span className="field-label">Rate a year (%)</span>
            <input className="input" required inputMode="decimal" value={f.rate} onChange={set("rate")} />
          </label>
          <label className="block">
            <span className="field-label">Depreciation before these books</span>
            <input className="input" inputMode="decimal" placeholder="0" value={f.opening_depreciation} onChange={set("opening_depreciation")} />
            <span className="hint">Only for assets in use before your books start; match your opening balances.</span>
          </label>
          <label className="block sm:col-span-2">
            <span className="field-label">Notes</span>
            <input className="input" maxLength={1000} value={f.notes} onChange={set("notes")} />
          </label>
        </div>
        <div className="flex justify-end">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            Add asset
          </button>
        </div>
      </form>

      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Depreciation up to</th>
              <th className="text-right">Amount</th>
              <th>Assets</th>
              <th className="text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {runs.length === 0 && (
              <tr>
                <td colSpan={4} className="text-slate-500">
                  No depreciation posted yet.
                </td>
              </tr>
            )}
            {runs.map((r) => (
              <tr key={r.id} className={r.reversal_journal_id ? "text-slate-400 line-through" : undefined}>
                <td className="whitespace-nowrap">{fmtDate(r.through)}</td>
                <td className="text-right tabular-nums">{moneyAlways(r.amount)}</td>
                <td className="text-xs">{r.lines.map((l) => `${l.code} ${moneyAlways(l.amount)}`).join(" · ")}</td>
                <td className="text-right">
                  {latestOpen?.id === r.id && (
                    <button
                      type="button"
                      className="link text-sm"
                      disabled={busy}
                      onClick={() => {
                        if (window.confirm("Undo this depreciation? Its entry is reversed and the assets go back to where they were."))
                          act(apiPost<DepreciationRun>(`/accounting/assets/depreciation/${r.id}/undo`), () => "Depreciation undone.");
                      }}
                    >
                      Undo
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

"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import ChartEditor from "@/components/accounting/ChartEditor";
import EmptyState from "@/components/ui/EmptyState";
import Icon from "@/components/ui/Icon";
import {
  type Account,
  type AccountType,
  type AccountingSettings,
  type AccountingStatus,
  GST_STATES,
  type Journal,
  TIER_LABEL,
  TYPE_LABEL,
  type TrialBalance,
  fyStart,
  money,
  moneyAlways,
} from "@/lib/accounting";
import { apiGet, apiPatch, apiPost, describeError } from "@/lib/client";

type Props = { status: AccountingStatus; settings: AccountingSettings | null; accounts: Account[]; journals: Journal[] };
type Tab = "journals" | "accounts" | "trial" | "settings";

function UpgradeNote({ what }: { what: string }) {
  return (
    <div className="card card-body flex flex-wrap items-center justify-between gap-3 text-sm">
      <span className="text-slate-600">{what} is part of Advanced accounting.</span>
      <Link href="/app/billing" className="btn btn-secondary btn-sm">
        See plans
      </Link>
    </div>
  );
}

function SetupForm({ onDone }: { onDone: (err: string | null) => void }) {
  const [f, setF] = useState({ legal_name: "", gst_registration: "regular", gstin: "", gst_state_code: "27", pan: "", books_start: fyStart() });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const registered = f.gst_registration !== "unregistered";
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const gstin = f.gstin.trim().toUpperCase();
    const res = await apiPost<AccountingSettings>("/accounting/setup", {
      legal_name: f.legal_name.trim(),
      gst_registration: f.gst_registration,
      gstin: registered ? gstin : null,
      gst_state_code: registered && gstin ? gstin.slice(0, 2) : f.gst_state_code,
      pan: f.pan.trim().toUpperCase() || null,
      books_start: f.books_start,
    });
    setBusy(false);
    onDone(res.ok ? null : describeError(res.error));
  }
  return (
    <form onSubmit={submit} className="card card-body space-y-4">
      <div>
        <h2 className="section-title">Set up your books</h2>
        <p className="mt-1 text-sm text-slate-600">
          We create a chart of accounts for a solar business (bank, cash, customers, suppliers, GST and the usual income and expense heads). You can rename accounts later.
        </p>
      </div>
      <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <label className="field-label sm:col-span-2">
          Legal name
          <input required value={f.legal_name} onChange={set("legal_name")} maxLength={160} placeholder="Sunrise EPC Private Limited" className="input" />
        </label>
        <label className="field-label">
          Books start on
          <input required type="date" value={f.books_start} onChange={set("books_start")} className="input" />
        </label>
        <label className="field-label">
          GST registration
          <select value={f.gst_registration} onChange={set("gst_registration")} className="input">
            <option value="regular">Regular</option>
            <option value="composition">Composition</option>
            <option value="unregistered">Not registered</option>
          </select>
        </label>
        {registered ? (
          <label className="field-label">
            GSTIN
            <input required value={f.gstin} onChange={set("gstin")} pattern="[0-9]{2}[A-Za-z0-9]{10}[0-9A-Za-z][Zz][0-9A-Za-z]" maxLength={15} placeholder="27AAPCS1234F1Z5" className="input font-mono uppercase" />
          </label>
        ) : (
          <label className="field-label">
            State
            <select value={f.gst_state_code} onChange={set("gst_state_code")} className="input">
              {GST_STATES.map(([c, n]) => (
                <option key={c} value={c}>
                  {c} · {n}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="field-label">
          PAN (optional)
          <input value={f.pan} onChange={set("pan")} pattern="[A-Za-z]{5}[0-9]{4}[A-Za-z]" maxLength={10} className="input font-mono uppercase" />
        </label>
      </fieldset>
      <button type="submit" className="btn btn-primary" disabled={busy}>
        Set up books
      </button>
    </form>
  );
}

function JournalForm({ accounts, onDone }: { accounts: Account[]; onDone: (err: string | null) => void }) {
  const today = new Date().toISOString().slice(0, 10);
  const blank = { account_id: "", debit: "", credit: "", description: "" };
  const [date, setDate] = useState(today);
  const [narration, setNarration] = useState("");
  const [lines, setLines] = useState([{ ...blank }, { ...blank }]);
  const [busy, setBusy] = useState(false);
  const active = accounts.filter((a) => a.is_active);
  const dr = lines.reduce((s, l) => s + (Number(l.debit) || 0), 0);
  const cr = lines.reduce((s, l) => s + (Number(l.credit) || 0), 0);
  const balanced = dr > 0 && Math.abs(dr - cr) < 0.005;
  const setLine = (i: number, k: keyof typeof blank, v: string) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const res = await apiPost<Journal>("/accounting/journals", {
      entry_date: date,
      narration: narration.trim() || null,
      lines: lines
        .filter((l) => l.account_id)
        .map((l) => ({ account_id: l.account_id, debit: l.debit || "0", credit: l.credit || "0", description: l.description.trim() || null })),
    });
    setBusy(false);
    if (res.ok) {
      setNarration("");
      setLines([{ ...blank }, { ...blank }]);
    }
    onDone(res.ok ? null : describeError(res.error));
  }

  return (
    <form onSubmit={submit} className="card card-body space-y-3">
      <h3 className="font-semibold text-slate-900">New journal entry</h3>
      <fieldset disabled={busy} className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-[10rem_1fr]">
          <label className="field-label">
            Date
            <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} className="input" />
          </label>
          <label className="field-label">
            Narration
            <input value={narration} onChange={(e) => setNarration(e.target.value)} maxLength={500} placeholder="Being rent for May paid by bank" className="input" />
          </label>
        </div>
        <div className="overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Account</th>
                <th className="w-36 text-right">Debit</th>
                <th className="w-36 text-right">Credit</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l, i) => (
                <tr key={i}>
                  <td>
                    <select aria-label={`Line ${i + 1} account`} value={l.account_id} onChange={(e) => setLine(i, "account_id", e.target.value)} className="input mt-0">
                      <option value="">Choose…</option>
                      {active.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.code} · {a.name}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <input aria-label={`Line ${i + 1} debit`} inputMode="decimal" value={l.debit} onChange={(e) => setLine(i, "debit", e.target.value)} disabled={!!l.credit} className="input mt-0 text-right tabular-nums" />
                  </td>
                  <td>
                    <input aria-label={`Line ${i + 1} credit`} inputMode="decimal" value={l.credit} onChange={(e) => setLine(i, "credit", e.target.value)} disabled={!!l.debit} className="input mt-0 text-right tabular-nums" />
                  </td>
                  <td>
                    <input aria-label={`Line ${i + 1} note`} value={l.description} onChange={(e) => setLine(i, "description", e.target.value)} maxLength={300} className="input mt-0" />
                  </td>
                </tr>
              ))}
              <tr>
                <td className="text-right font-medium">Total</td>
                <td className="text-right font-medium tabular-nums">{moneyAlways(dr)}</td>
                <td className="text-right font-medium tabular-nums">{moneyAlways(cr)}</td>
                <td className={balanced ? "text-emerald-700" : "text-amber-700"}>{balanced ? "Balanced" : `Difference ${moneyAlways(Math.abs(dr - cr))}`}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines([...lines, { ...blank }])}>
            <Icon name="plus" className="h-4 w-4" />
            Add line
          </button>
          <button type="submit" className="btn btn-primary" disabled={!balanced}>
            Post entry
          </button>
        </div>
      </fieldset>
    </form>
  );
}

function JournalRow({ j, canReverse, onDone }: { j: Journal; canReverse: boolean; onDone: (msg: string | null, err: string | null) => void }) {
  const [open, setOpen] = useState(false);
  const [detail, setDetail] = useState<Journal | null>(null);
  async function toggle() {
    if (!open && !detail) {
      const res = await apiGet<Journal>(`/accounting/journals/${j.id}`);
      if (res.ok) setDetail(res.data);
    }
    setOpen(!open);
  }
  async function reverse() {
    const res = await apiPost<Journal>(`/accounting/journals/${j.id}/reverse`, { entry_date: new Date().toISOString().slice(0, 10) });
    onDone(res.ok ? `${j.number} reversed by ${res.data.number}.` : null, res.ok ? null : describeError(res.error));
  }
  return (
    <>
      <tr>
        <td className="whitespace-nowrap">{j.entry_date}</td>
        <td>
          <button type="button" onClick={toggle} className="link font-mono text-sm" aria-expanded={open}>
            {j.number}
          </button>
          {j.reversed_by_id && <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600">Reversed</span>}
        </td>
        <td className="text-slate-600">{j.narration}</td>
        <td className="capitalize text-slate-500">{j.source_type.replaceAll("_", " ")}</td>
        <td className="text-right tabular-nums">{moneyAlways(j.total)}</td>
        <td className="text-right">
          {canReverse && j.source_type === "manual" && !j.reversed_by_id && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={reverse}>
              Reverse
            </button>
          )}
        </td>
      </tr>
      {open && detail?.lines && (
        <tr>
          <td colSpan={6} className="bg-slate-50">
            <table className="w-full text-sm">
              <tbody>
                {detail.lines.map((l) => (
                  <tr key={l.line_no}>
                    <td className="py-1 pr-3">
                      <span className="font-mono text-xs text-slate-500">{l.account_code}</span> {l.account_name}
                      {l.description && <span className="text-slate-500"> · {l.description}</span>}
                    </td>
                    <td className="w-32 py-1 text-right tabular-nums">{money(l.debit)}</td>
                    <td className="w-32 py-1 text-right tabular-nums">{money(l.credit)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </td>
        </tr>
      )}
    </>
  );
}

function BankCashForm({ onDone }: { onDone: (err: string | null) => void }) {
  const [kind, setKind] = useState<"bank" | "cash">("bank");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const res = await apiPost<Account>("/accounting/accounts", {
      code: code.trim().toUpperCase(),
      name: name.trim(),
      type: "asset",
      group_name: "Cash and cash equivalents",
      kind,
    });
    setBusy(false);
    if (res.ok) {
      setCode("");
      setName("");
    }
    onDone(res.ok ? null : describeError(res.error));
  }
  return (
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-[8rem_8rem_1fr_auto] sm:items-end">
      <label className="field-label">
        Kind
        <select value={kind} onChange={(e) => setKind(e.target.value as "bank" | "cash")} className="input">
          <option value="bank">Bank</option>
          <option value="cash">Cash</option>
        </select>
      </label>
      <label className="field-label">
        Code
        <input required value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} pattern="[0-9A-Z][0-9A-Z.\-]{0,19}" placeholder="1201" className="input font-mono" />
      </label>
      <label className="field-label">
        Name
        <input required value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="HDFC current account" className="input" />
      </label>
      <button type="submit" className="btn btn-secondary" disabled={busy}>
        <Icon name="plus" className="h-4 w-4" />
        Add account
      </button>
    </form>
  );
}

function TrialBalancePanel() {
  const [asOf, setAsOf] = useState(new Date().toISOString().slice(0, 10));
  const [tb, setTb] = useState<TrialBalance | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function load(e?: React.FormEvent) {
    e?.preventDefault();
    const res = await apiGet<TrialBalance>(`/accounting/reports/trial-balance?as_of=${asOf}`);
    setTb(res.ok ? res.data : null);
    setError(res.ok ? null : describeError(res.error));
  }
  return (
    <div className="space-y-3">
      <form onSubmit={load} className="flex items-end gap-2">
        <label className="field-label">
          As of
          <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} className="input" />
        </label>
        <button type="submit" className="btn btn-secondary">
          Show
        </button>
      </form>
      {error && <p role="alert" className="alert-error">{error}</p>}
      {tb && (
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Account</th>
                <th>Group</th>
                <th className="text-right">Debit</th>
                <th className="text-right">Credit</th>
              </tr>
            </thead>
            <tbody>
              {tb.rows.length === 0 && (
                <tr>
                  <td colSpan={4} className="text-slate-500">
                    Nothing posted up to this date.
                  </td>
                </tr>
              )}
              {tb.rows.map((r) => (
                <tr key={r.account_id}>
                  <td>
                    <span className="font-mono text-xs text-slate-500">{r.code}</span> {r.name}
                  </td>
                  <td className="text-slate-500">{r.group_name}</td>
                  <td className="text-right tabular-nums">{money(r.debit)}</td>
                  <td className="text-right tabular-nums">{money(r.credit)}</td>
                </tr>
              ))}
              <tr>
                <td colSpan={2} className="text-right font-semibold">
                  Total
                </td>
                <td className="text-right font-semibold tabular-nums">{moneyAlways(tb.total_debit)}</td>
                <td className="text-right font-semibold tabular-nums">{moneyAlways(tb.total_credit)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function SettingsPanel({ settings, canLock, onDone }: { settings: AccountingSettings; canLock: boolean; onDone: (msg: string | null, err: string | null) => void }) {
  const [lock, setLock] = useState(settings.lock_date ?? "");
  const [busy, setBusy] = useState(false);
  async function saveLock(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const res = await apiPatch<AccountingSettings>("/accounting/settings", { lock_date: lock || null });
    setBusy(false);
    onDone(res.ok ? (lock ? `Books locked up to ${lock}.` : "Books unlocked.") : null, res.ok ? null : describeError(res.error));
  }
  const rows: [string, string][] = [
    ["Legal name", settings.legal_name],
    ["GST registration", settings.gst_registration],
    ["GSTIN", settings.gstin ?? "Not registered"],
    ["State code", settings.gst_state_code],
    ["PAN", settings.pan ?? "Not given"],
    ["Currency", settings.base_currency],
    ["Books start", settings.books_start],
  ];
  return (
    <div className="space-y-4">
      <dl className="card card-body grid gap-3 text-sm sm:grid-cols-2">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt className="text-slate-500">{k}</dt>
            <dd className="font-medium capitalize text-slate-900">{v}</dd>
          </div>
        ))}
      </dl>
      {canLock ? (
        <form onSubmit={saveLock} className="card card-body space-y-3">
          <h3 className="font-semibold text-slate-900">Lock the books</h3>
          <p className="text-sm text-slate-600">Nothing can be posted on or before the lock date. Lock a month once its GST returns are filed.</p>
          <div className="flex items-end gap-2">
            <label className="field-label">
              Locked up to
              <input type="date" value={lock} min={settings.books_start} onChange={(e) => setLock(e.target.value)} className="input" />
            </label>
            <button type="submit" className="btn btn-secondary" disabled={busy}>
              Save
            </button>
          </div>
        </form>
      ) : (
        <UpgradeNote what="Locking the books after a period is closed" />
      )}
    </div>
  );
}

export default function AccountingBoard({ status, settings, accounts, journals }: Props) {
  const router = useRouter();
  const [tab, setTab] = useState<Tab>("journals");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const can = status.features;
  const grouped = useMemo(() => {
    const g: Partial<Record<AccountType, Account[]>> = {};
    for (const a of accounts) (g[a.type] ??= []).push(a);
    return g;
  }, [accounts]);

  const report = (msg: string | null, err: string | null) => {
    setError(err);
    setNotice(msg);
    if (!err) router.refresh();
  };

  if (status.tier === "none") {
    return (
      <EmptyState icon="card" title="Accounting is not on your plan" action={<Link href="/app/billing" className="btn btn-primary">See plans</Link>}>
        Choose a plan with Basic or Advanced accounting to keep your books here.
      </EmptyState>
    );
  }
  if (!status.set_up || !settings) {
    return (
      <div className="space-y-4">
        {error && <p role="alert" className="alert-error">{error}</p>}
        <SetupForm onDone={(err) => report(err ? null : "Your books are set up.", err)} />
      </div>
    );
  }

  const tabs: [Tab, string][] = [
    ["journals", "Journal"],
    ["accounts", "Chart of accounts"],
    ["trial", "Trial balance"],
    ["settings", "Settings"],
  ];
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div role="tablist" aria-label="Accounting sections" className="flex gap-1 overflow-x-auto border-b border-slate-200">
          {tabs.map(([k, label]) => (
            <button
              key={k}
              type="button"
              role="tab"
              aria-selected={tab === k}
              onClick={() => {
                setTab(k);
                setError(null);
                setNotice(null);
              }}
              className={`-mb-px whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium ${tab === k ? "border-brand text-brand-dark" : "border-transparent text-slate-500 hover:text-slate-800"}`}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="rounded-full bg-brand-soft px-3 py-1 text-xs font-semibold text-brand-dark">{TIER_LABEL[status.tier]}</span>
      </div>
      {error && <p role="alert" className="alert-error">{error}</p>}
      {notice && <p role="status" className="alert-success">{notice}</p>}

      {tab === "journals" && (
        <>
          {can["journals.manual"] ? <JournalForm accounts={accounts} onDone={(err) => report(err ? null : "Entry posted.", err)} /> : <UpgradeNote what="Posting your own journal entries" />}
          <div className="card overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Number</th>
                  <th>Narration</th>
                  <th>From</th>
                  <th className="text-right">Amount</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {journals.length === 0 && (
                  <tr>
                    <td colSpan={6} className="text-slate-500">
                      Nothing posted yet.
                    </td>
                  </tr>
                )}
                {journals.map((j) => (
                  <JournalRow key={j.id} j={j} canReverse={!!can["journals.reverse"]} onDone={report} />
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === "accounts" && can["accounts.manage"] && <ChartEditor accounts={accounts} onDone={report} />}

      {tab === "accounts" && !can["accounts.manage"] && (
        <>
          <div className="card card-body">
            <BankCashForm onDone={(err) => report(err ? null : "Account added.", err)} />
          </div>
          {(Object.keys(TYPE_LABEL) as AccountType[]).map((t) =>
            grouped[t]?.length ? (
              <div key={t} className="card overflow-x-auto">
                <h3 className="px-4 pt-4 font-semibold text-slate-900">{TYPE_LABEL[t]}</h3>
                <table className="data-table">
                  <tbody>
                    {grouped[t]!.map((a) => (
                      <tr key={a.id} className={a.is_active ? "" : "opacity-50"}>
                        <td className="w-24 font-mono text-sm">{a.code}</td>
                        <td>{a.name}</td>
                        <td className="text-slate-500">{a.group_name}</td>
                        <td className="capitalize text-slate-500">{a.kind === "general" ? "" : a.kind}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null,
          )}
        </>
      )}

      {tab === "trial" && (can["reports.trial_balance"] ? <TrialBalancePanel /> : <UpgradeNote what="The trial balance" />)}

      {tab === "settings" && <SettingsPanel settings={settings} canLock={!!can["period.lock"]} onDone={report} />}
    </div>
  );
}

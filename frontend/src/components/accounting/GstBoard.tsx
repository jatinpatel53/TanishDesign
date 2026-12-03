"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { type AccountingSettings, GST_RETURN_LABEL, type GstCalendar, type GstReturnType, periodLabel, today } from "@/lib/accounting";
import { apiPatch, apiPost, describeError } from "@/lib/client";

export function GstSettings({ settings }: { settings: AccountingSettings }) {
  const router = useRouter();
  const [filing, setFiling] = useState(settings.gst_filing ?? "");
  const [rate, setRate] = useState(settings.composition_rate ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const composition = settings.gst_registration === "composition";
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const r = await apiPatch<AccountingSettings>("/accounting/settings", composition ? { composition_rate: rate || null } : { gst_filing: filing || null });
    setBusy(false);
    if (r.ok) {
      setError(null);
      router.refresh();
    } else setError(describeError(r.error));
  }
  return (
    <form onSubmit={save} className="card card-body flex flex-wrap items-end gap-3 text-sm">
      {composition ? (
        <label className="field">
          <span className="label">Composition tax rate (%)</span>
          <input className="input w-32" inputMode="decimal" required value={rate} onChange={(e) => setRate(e.target.value)} placeholder="1.00" />
        </label>
      ) : (
        <label className="field">
          <span className="label">How you file</span>
          <select className="input" required value={filing} onChange={(e) => setFiling(e.target.value)}>
            <option value="" disabled>
              Choose…
            </option>
            <option value="monthly">Monthly GSTR-1 and GSTR-3B</option>
            <option value="quarterly">Quarterly (QRMP scheme)</option>
          </select>
        </label>
      )}
      <button type="submit" className="btn btn-secondary" disabled={busy}>
        Save
      </button>
      {error && <p className="alert-error w-full">{error}</p>}
    </form>
  );
}

function monthsOf(start: string, end: string): string[] {
  const out: string[] = [];
  let [y, m] = [Number(start.slice(0, 4)), Number(start.slice(5, 7))];
  const last = end.slice(0, 7);
  while (`${y}-${String(m).padStart(2, "0")}` <= last) {
    out.push(`${String(m).padStart(2, "0")}${y}`);
    [y, m] = m === 12 ? [y + 1, 1] : [y, m + 1];
  }
  return out;
}

export function GstCalendarTable({ cal, with2b }: { cal: GstCalendar; with2b: boolean }) {
  const now = today();
  if (!cal.periods.length) return null;
  const types = [...new Set(cal.periods.flatMap((p) => Object.keys(p.returns)))] as GstReturnType[];
  return (
    <div className="card overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>Period</th>
            {types.map((t) => (
              <th key={t}>{GST_RETURN_LABEL[t]}</th>
            ))}
            {with2b && <th>GSTR-2B</th>}
          </tr>
        </thead>
        <tbody>
          {cal.periods.map((p) => (
            <tr key={p.period}>
              <td className="whitespace-nowrap">
                {periodLabel(p.period)}
                {p.start.slice(5, 7) !== p.end.slice(5, 7) && <span className="block text-xs text-slate-500">{p.start} to {p.end}</span>}
              </td>
              {types.map((t) => {
                const due = p.returns[t];
                const f = p.filed[t];
                const label = f ? (f.status === "amending" ? "Amending" : `Filed ${f.filed_on}`) : p.start > now ? `Due ${due}` : due && due < now ? `Overdue (${due})` : `Due ${due}`;
                const cls = f ? (f.status === "amending" ? "text-amber-700" : "text-emerald-700") : due && due < now ? "text-red-700" : "text-slate-600";
                return (
                  <td key={t}>
                    {p.start <= now ? (
                      <Link href={`/app/accounting/gst/${t}/${p.period}`} className={`link text-sm ${cls}`}>
                        {label}
                      </Link>
                    ) : (
                      <span className="text-sm text-slate-400">{label}</span>
                    )}
                    {t === "GSTR1" && p.filed.GSTR1A && <span className="block text-xs text-emerald-700">GSTR-1A filed</span>}
                  </td>
                );
              })}
              {with2b && (
                <td className="text-sm">
                  {monthsOf(p.start, p.end)
                    .filter((code) => `${code.slice(2)}-${code.slice(0, 2)}` <= now.slice(0, 7))
                    .map((code) => (
                      <Link key={code} href={`/app/accounting/gst/2b/${code}`} className="link mr-2">
                        {periodLabel(code)}
                      </Link>
                    ))}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function FileReturn({ type, period }: { type: GstReturnType; period: string }) {
  const router = useRouter();
  const [on, setOn] = useState(today());
  const [arn, setArn] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function file(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const r = await apiPost<unknown>(`/accounting/gst/returns/${type}/${period}/filed`, { filed_on: on, arn: arn.trim().toUpperCase() || null });
    setBusy(false);
    if (r.ok) router.refresh();
    else setError(describeError(r.error));
  }
  return (
    <form onSubmit={file} className="card card-body flex flex-wrap items-end gap-3 text-sm">
      <p className="w-full text-slate-600">After you file on the GST portal, record it here. The figures are frozen with it, and a filed GSTR-1 or CMP-08 locks the period&apos;s sales.</p>
      <label className="field">
        <span className="label">Filed on</span>
        <input className="input" type="date" required value={on} onChange={(e) => setOn(e.target.value)} />
      </label>
      <label className="field">
        <span className="label">ARN</span>
        <input className="input font-mono uppercase" maxLength={20} value={arn} onChange={(e) => setArn(e.target.value)} />
      </label>
      <button type="submit" className="btn btn-primary" disabled={busy}>
        Record as filed
      </button>
      {error && <p className="alert-error w-full">{error}</p>}
    </form>
  );
}

export function AmendButton({ period }: { period: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function amend() {
    if (!window.confirm("Reopen this GSTR-1 so sales in the period can be corrected and sent in GSTR-1A? This is allowed once, and only before GSTR-3B is filed.")) return;
    setBusy(true);
    const r = await apiPost<unknown>(`/accounting/gst/returns/GSTR1/${period}/amend`);
    setBusy(false);
    if (r.ok) router.push(`/app/accounting/gst/GSTR1A/${period}`);
    else setError(describeError(r.error));
  }
  return (
    <div className="space-y-2">
      <button type="button" className="btn btn-secondary" disabled={busy} onClick={amend}>
        Amend through GSTR-1A
      </button>
      {error && <p className="alert-error">{error}</p>}
    </div>
  );
}

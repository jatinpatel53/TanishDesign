"use client";

import { useMemo, useState } from "react";

import { type ApiError, apiCall, apiPost, describeError } from "@/lib/client";
import type { JnmCompany, PlatformJnm } from "@/lib/jnm";

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

export default function JnmAccessPanel({ initial }: { initial: PlatformJnm | null }) {
  const [data, setData] = useState<PlatformJnm | null>(initial);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [source, setSource] = useState(initial?.source_organization_id ?? "");

  const done = (res: { ok: true; data: PlatformJnm } | { ok: false; error: ApiError }, msg: string) => {
    setBusy(null);
    if (res.ok) {
      setData(res.data);
      setError(null);
      setNotice(msg);
    } else {
      setNotice(null);
      setError(describeError(res.error));
    }
  };

  const companies = useMemo(() => {
    // JNM and the companies already allowed come first; the rest follow by name.
    const rank = (c: JnmCompany) => (c.is_source ? 0 : c.granted ? 1 : 2);
    const all = [...(data?.companies ?? [])].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
    const needle = q.trim().toLowerCase();
    return needle ? all.filter((c) => c.name.toLowerCase().includes(needle)) : all;
  }, [data, q]);

  if (!data) return <p className="alert-error">JNM stock settings could not be loaded. Reload the page.</p>;

  async function saveSource() {
    setBusy("source");
    const res = await apiCall<PlatformJnm>("PUT", "/platform/jnm-stock/source", { organization_id: source || null });
    done(res, source ? "JNM's company is set. Its shared stock items are what allowed companies see." : "JNM stock is switched off for everyone.");
  }

  async function grant(c: JnmCompany) {
    setBusy(c.organization_id);
    const res = await apiPost<PlatformJnm>(`/platform/jnm-stock/companies/${c.organization_id}/grant`, {
      note: notes[c.organization_id]?.trim() || null,
    });
    done(res, `${c.name} can now see JNM stock and price bills of materials from it.`);
  }

  async function revoke(c: JnmCompany) {
    setBusy(c.organization_id);
    const res = await apiPost<PlatformJnm>(`/platform/jnm-stock/companies/${c.organization_id}/revoke`, {});
    done(res, `${c.name} can no longer see JNM stock. Draft bills of materials priced from it now ask for another price.`);
  }

  const granted = data.companies.filter((c) => c.granted).length;

  return (
    <div className="space-y-5">
      {error && <p role="alert" className="alert-error">{error}</p>}
      {notice && <p role="status" className="alert-success">{notice}</p>}

      <section className="card card-body" aria-labelledby="jnm-source">
        <h2 id="jnm-source" className="text-base font-semibold text-slate-900">JNM&apos;s company</h2>
        <p className="mt-1 text-sm text-slate-600">
          The company whose stock is JNM stock. In that company, an owner or admin marks which stock items are shared and at what price.
        </p>
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <label className="min-w-0 flex-1 text-sm font-medium text-slate-700 sm:max-w-sm">
            Company
            <select className="input" value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="">Not set (JNM stock off)</option>
              {data.companies.map((c) => (
                <option key={c.organization_id} value={c.organization_id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy !== null || source === (data.source_organization_id ?? "")}
            onClick={saveSource}
          >
            {busy === "source" ? "Saving…" : "Save"}
          </button>
        </div>
        <dl className="mt-4 grid grid-cols-3 gap-3 text-sm">
          <div className="rounded-lg bg-slate-50 p-3">
            <dt className="text-xs text-slate-500">Shared items</dt>
            <dd className="text-lg font-semibold tabular-nums text-slate-900">{data.shared_items}</dd>
          </div>
          <div className="rounded-lg bg-slate-50 p-3">
            <dt className="text-xs text-slate-500">With a price</dt>
            <dd className="text-lg font-semibold tabular-nums text-slate-900">{data.priced_items}</dd>
          </div>
          <div className="rounded-lg bg-slate-50 p-3">
            <dt className="text-xs text-slate-500">Companies allowed</dt>
            <dd className="text-lg font-semibold tabular-nums text-slate-900">{granted}</dd>
          </div>
        </dl>
      </section>

      <section className="space-y-3" aria-labelledby="jnm-companies">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 id="jnm-companies" className="text-base font-semibold text-slate-900">Who can see JNM stock</h2>
            <p className="text-sm text-slate-600">Only companies you allow see JNM stock or can use its prices. You can take access away at any time.</p>
          </div>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter companies" aria-label="Filter companies" className="input mt-0 w-full sm:w-64" />
        </div>
        {!data.source_organization_id && (
          <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Set JNM&apos;s company first. Until then nobody sees JNM stock, even companies you allow.</p>
        )}
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Company</th>
                <th>Access</th>
                <th>Note</th>
                <th className="text-right">Action</th>
              </tr>
            </thead>
            <tbody>
              {companies.length === 0 && (
                <tr>
                  <td colSpan={4} className="text-slate-500">No companies found.</td>
                </tr>
              )}
              {companies.map((c) => (
                <tr key={c.organization_id}>
                  <td>
                    <span className="font-medium text-slate-900">{c.name}</span>
                    {c.is_source && <span className="ml-2 rounded-full bg-brand-soft px-2 py-0.5 text-xs font-semibold text-brand-dark">JNM</span>}
                  </td>
                  <td>
                    {c.is_source ? (
                      <span className="text-sm text-slate-500">Owns the stock</span>
                    ) : c.granted ? (
                      <span className="text-sm">
                        <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-800 ring-1 ring-inset ring-emerald-200">Allowed</span>
                        <span className="mt-0.5 block text-xs text-slate-500">
                          since {c.granted_at ? when(c.granted_at) : "—"}
                          {c.granted_by_name ? ` by ${c.granted_by_name}` : ""}
                        </span>
                      </span>
                    ) : (
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-600 ring-1 ring-inset ring-slate-200">Not allowed</span>
                    )}
                  </td>
                  <td className="text-sm text-slate-600">
                    {c.granted ? (
                      c.note || "—"
                    ) : c.is_source ? (
                      "—"
                    ) : (
                      <input
                        className="input mt-0 min-w-40"
                        maxLength={500}
                        placeholder="Why (optional)"
                        aria-label={`Note for ${c.name}`}
                        value={notes[c.organization_id] ?? ""}
                        onChange={(e) => setNotes({ ...notes, [c.organization_id]: e.target.value })}
                      />
                    )}
                  </td>
                  <td className="text-right">
                    {!c.is_source &&
                      (c.granted ? (
                        <button type="button" className="btn btn-danger btn-sm" disabled={busy !== null} onClick={() => revoke(c)}>
                          {busy === c.organization_id ? "Removing…" : "Remove access"}
                        </button>
                      ) : (
                        <button type="button" className="btn btn-secondary btn-sm" disabled={busy !== null} onClick={() => grant(c)}>
                          {busy === c.organization_id ? "Allowing…" : "Allow"}
                        </button>
                      ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {data.history.length > 0 && (
        <section className="card card-body" aria-labelledby="jnm-history">
          <h2 id="jnm-history" className="text-base font-semibold text-slate-900">Access history</h2>
          <ul className="mt-2 divide-y divide-slate-100 text-sm">
            {data.history.map((h, i) => (
              <li key={i} className="py-2 text-slate-700">
                <span className="font-medium text-slate-900">{h.organization_name}</span>: allowed {when(h.granted_at)}
                {h.granted_by_name ? ` by ${h.granted_by_name}` : ""}
                {h.revoked_at ? `, removed ${when(h.revoked_at)}${h.revoked_by_name ? ` by ${h.revoked_by_name}` : ""}` : ""}
                {h.note ? <span className="text-slate-500"> · {h.note}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

import Link from "next/link";
import { notFound } from "next/navigation";

import AccountingTabs from "@/components/accounting/AccountingTabs";
import { AmendButton, FileReturn } from "@/components/accounting/GstBoard";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import { GST_RETURN_LABEL, type GstPrepared, type GstReturnType, moneyAlways, periodLabel } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "GST return" };

const PATH: Record<GstReturnType, string> = { GSTR1: "gstr1", GSTR1A: "gstr1a", GSTR3B: "gstr3b", CMP08: "cmp08", GSTR9: "gstr9", GSTR9C: "gstr9c" };
const ANNUAL = new Set<GstReturnType>(["GSTR9", "GSTR9C"]);

const LABELS: Record<string, string> = {
  table4: "4. Outward supplies on which tax is payable",
  table5: "5. Outward supplies with no tax payable",
  table6: "6. Input credit availed",
  table7: "7. Input credit reversed",
  table8: "8. Input credit as per GSTR-2B",
  table9: "9. Tax paid",
  turnover: "Turnover",
  tax: "Output tax",
  itc: "Input credit",
};

function Worksheet({ payload }: { payload: Record<string, unknown> }) {
  const sections = Object.entries(payload).filter(([k, v]) => k in LABELS && v && typeof v === "object");
  return (
    <div className="space-y-4">
      {sections.map(([k, v]) => (
        <div key={k} className="card overflow-x-auto">
          <h3 className="px-4 pt-4 font-semibold text-slate-900">{LABELS[k]}</h3>
          <table className="data-table">
            <tbody>
              {Object.entries(v as Record<string, unknown>).map(([row, val]) => (
                <tr key={row}>
                  <td className="text-slate-600">{row.replaceAll("_", " ")}</td>
                  <td className="text-right tabular-nums">
                    {typeof val === "object" && val
                      ? Object.entries(val as Record<string, number>)
                          .map(([h, n]) => `${h.replace("amt", "").replace("txval", "taxable").toUpperCase()} ${moneyAlways(n)}`)
                          .join(" · ")
                      : moneyAlways(Number(val))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {typeof payload.note === "string" && <p className="hint">{payload.note}</p>}
    </div>
  );
}
type Totals = { count: number; txval: number; iamt: number; camt: number; samt: number };
type Heads = Record<"iamt" | "camt" | "samt", number>;

const m = (v: unknown) => moneyAlways(Number(v ?? 0));

function Gstr1Summary({ s }: { s: Record<string, unknown> }) {
  const rows: [string, string][] = [
    ["b2b", "B2B invoices (4A)"],
    ["b2cl", "B2C large invoices (5)"],
    ["b2cs", "B2C others (7), rows"],
    ["cdnr", "Credit notes, registered (9B)"],
    ["cdnur", "Credit notes, unregistered (9B)"],
  ];
  const hsn = s.hsn as { b2b: number; b2c: number };
  return (
    <div className="card overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>Table</th>
            <th className="text-right">Count</th>
            <th className="text-right">Taxable value</th>
            <th className="text-right">IGST</th>
            <th className="text-right">CGST</th>
            <th className="text-right">SGST</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([k, l]) => {
            const t = s[k] as Totals;
            return (
              <tr key={k}>
                <td>{l}</td>
                <td className="text-right tabular-nums">{t.count}</td>
                <td className="text-right tabular-nums">{m(t.txval)}</td>
                <td className="text-right tabular-nums">{m(t.iamt)}</td>
                <td className="text-right tabular-nums">{m(t.camt)}</td>
                <td className="text-right tabular-nums">{m(t.samt)}</td>
              </tr>
            );
          })}
          <tr>
            <td>Nil-rated supplies (8)</td>
            <td />
            <td className="text-right tabular-nums">{m(s.nil)}</td>
            <td colSpan={3} />
          </tr>
          <tr>
            <td>HSN summary (12)</td>
            <td colSpan={5} className="text-slate-600">
              {hsn.b2b} B2B rows, {hsn.b2c} B2C rows
            </td>
          </tr>
          <tr>
            <td>Documents issued (13)</td>
            <td className="text-right tabular-nums">{String(s.documents)}</td>
            <td colSpan={4} />
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function Gstr3bSummary({ p }: { p: GstPrepared }) {
  const s = p.summary as Record<"tax_due" | "paid_by_credit" | "cash" | "credit_left", Heads>;
  const sup = (p.payload.sup_details as Record<string, Record<string, number>>).osup_det;
  const rows: [string, Heads][] = [
    ["Tax on outward supplies (3.1a)", s.tax_due],
    ["Paid from input credit", s.paid_by_credit],
    ["Payable in cash", s.cash],
    ["Credit carried forward", s.credit_left],
  ];
  return (
    <div className="space-y-2">
      <p className="text-sm text-slate-600">Taxable outward supplies ₹ {m(sup.txval)}. Credit is set off in the Rule 88A order: IGST credit first.</p>
      {p.summary.itc_2b ? (
        <p className="text-sm text-slate-600">
          Credit available in GSTR-2B: IGST {m((p.summary.itc_2b as Heads).iamt)} · CGST {m((p.summary.itc_2b as Heads).camt)} · SGST {m((p.summary.itc_2b as Heads).samt)}.{" "}
          <Link className="link" href={`/app/accounting/gst/2b/${p.period}`}>
            Matching
          </Link>
        </p>
      ) : null}
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th />
              <th className="text-right">IGST</th>
              <th className="text-right">CGST</th>
              <th className="text-right">SGST</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([l, h]) => (
              <tr key={l}>
                <td className={l === "Payable in cash" ? "font-semibold" : ""}>{l}</td>
                <td className="text-right tabular-nums">{m(h.iamt)}</td>
                <td className="text-right tabular-nums">{m(h.camt)}</td>
                <td className="text-right tabular-nums">{m(h.samt)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default async function GstReturnPage({ params }: { params: Promise<{ type: string; period: string }> }) {
  const { type, period } = await params;
  if (!(type in PATH)) notFound();
  const t = type as GstReturnType;
  if (!(ANNUAL.has(t) ? /^\d{4}-\d{2}$/ : /^\d{6}$/).test(period)) notFound();
  const { status } = await requireBooks(`/app/accounting/gst/${t}/${period}`);
  const p = await serverGet<GstPrepared>(`/accounting/gst/${PATH[t]}/${period}`);
  const canAmend = !!status.features["gst.amend"];
  const g1 = t === "GSTR1A" ? await serverGet<GstPrepared>(`/accounting/gst/gstr1/${period}`) : null;
  return (
    <>
      <PageHeader
        back={{ href: "/app/accounting/gst", label: "GST returns" }}
        title={`${GST_RETURN_LABEL[t]} · ${periodLabel(period)}`}
        description={p ? `${p.start} to ${p.end}` : undefined}
        actions={
          p ? (
            <a href={`/api/v1/accounting/gst/${PATH[t]}/${period}?format=json`} className="btn btn-secondary" download>
              Download JSON
            </a>
          ) : undefined
        }
      />
      <AccountingTabs />
      {!p ? (
        <p className="alert-error">This return could not be prepared. Check the GST settings on the GST returns page.</p>
      ) : (
        <div className="space-y-4">
          {p.filed && (
            <p className={p.filed.status === "amending" ? "alert-error" : "alert-success"}>
              {p.filed.status === "amending" ? (
                <>
                  Open for amendment. Correct the sales, then file{" "}
                  <Link className="link" href={`/app/accounting/gst/GSTR1A/${period}`}>
                    GSTR-1A
                  </Link>
                  .
                </>
              ) : (
                <>
                  Filed on {p.filed.filed_on}
                  {p.filed.arn ? `, ARN ${p.filed.arn}` : ""}.
                </>
              )}
            </p>
          )}
          {t === "GSTR1" && <Gstr1Summary s={p.summary} />}
          {t === "GSTR1A" && (
            <div className="card card-body text-sm">
              {Object.keys(p.summary.changed as object).length === 0
                ? "Nothing has changed since the filed GSTR-1."
                : Object.entries(p.summary.changed as Record<string, number>)
                    .map(([k, v]) => `${k.toUpperCase()}: ${v}`)
                    .join(" · ")}
            </div>
          )}
          {t === "GSTR3B" && <Gstr3bSummary p={p} />}
          {ANNUAL.has(t) && <Worksheet payload={p.payload} />}
          {t === "CMP08" && (
            <div className="card card-body text-sm">
              Turnover ₹ {m((p.payload.outward as Record<string, number>).txval)} at {String(p.payload.rate)}%: tax payable ₹ {m(p.summary.tax_payable)} (half CGST, half SGST).
            </div>
          )}
          {!p.filed && (t !== "GSTR1A" || g1?.filed?.status === "amending") && <FileReturn type={t} period={period} />}
          {t === "GSTR1" && p.filed?.status === "filed" && canAmend && <AmendButton period={period} />}
          <p className="hint">
            Prepared from your books. Nil-rated, exempt and non-GST supplies are all reported as nil-rated for now, and advances (table 11) are not included. Filing straight to the portal through a GST Suvidha Provider is not set up.
          </p>
        </div>
      )}
    </>
  );
}

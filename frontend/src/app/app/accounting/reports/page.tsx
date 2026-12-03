import Link from "next/link";

import AccountingTabs from "@/components/accounting/AccountingTabs";
import YearClosePanel from "@/components/accounting/YearClosePanel";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import {
  type Account,
  type BalanceSheet,
  type CashFlow,
  type GstSummary,
  type Journal,
  type LedgerView,
  type PartyBalance,
  type ProfitAndLoss,
  type ProjectProfit,
  type StatementGroup,
  type YearCloseStatus,
  moneyAlways,
} from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "Accounting reports" };

type Search = { tab?: string; account?: string; customer?: string; date_from?: string; date_to?: string; as_of?: string };
type Statement = {
  name: string;
  date_from: string;
  date_to: string;
  opening: string;
  closing: string;
  lines: { on: string; kind: string; number: string; reference: string | null; debit: string; credit: string; balance: string }[];
};

const TABS: [string, string][] = [
  ["customers", "Customer balances"],
  ["suppliers", "Supplier balances"],
  ["cash", "Cash and bank book"],
  ["gst", "GST summary"],
  ["profit", "Project profit"],
  ["registers", "Registers"],
];
const ADVANCED: [string, string][] = [
  ["pl", "Profit and loss"],
  ["bs", "Balance sheet"],
  ["cf", "Cash flow"],
  ["day", "Day book"],
  ["year", "Year-end close"],
];
const AGE: [keyof PartyBalance["ageing"], string][] = [
  ["current", "Not due"],
  ["1_30", "1–30 days"],
  ["31_60", "31–60"],
  ["61_90", "61–90"],
  ["over_90", "Over 90"],
];

const m = (v: string | number) => moneyAlways(v);

function Range({ sp, extra }: { sp: Search; extra?: Record<string, string> }) {
  return (
    <form method="get" className="mb-4 flex flex-wrap items-end gap-3 text-sm">
      <input type="hidden" name="tab" value={sp.tab ?? "customers"} />
      {Object.entries(extra ?? {}).map(([k, v]) => (
        <input key={k} type="hidden" name={k} value={v} />
      ))}
      <label className="field">
        <span className="label">From</span>
        <input className="input" type="date" name="date_from" defaultValue={sp.date_from} />
      </label>
      <label className="field">
        <span className="label">To</span>
        <input className="input" type="date" name="date_to" defaultValue={sp.date_to} />
      </label>
      <button type="submit" className="btn btn-secondary">
        Show
      </button>
      <span className="hint">Blank dates mean this financial year to date.</span>
    </form>
  );
}

function Balances({ rows, kind }: { rows: PartyBalance[]; kind: "customers" | "suppliers" }) {
  const total = rows.reduce((s, r) => s + Number(r.balance), 0);
  return (
    <div className="card overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>{kind === "customers" ? "Customer" : "Supplier"}</th>
            {AGE.map(([k, l]) => (
              <th key={k} className="text-right">
                {l}
              </th>
            ))}
            <th className="text-right">Advance</th>
            <th className="text-right">Balance</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={8} className="text-slate-500">
                Nothing outstanding.
              </td>
            </tr>
          )}
          {rows.map((r) => (
            <tr key={r.party_id}>
              <td>
                {kind === "customers" ? (
                  <Link className="link" href={`/app/accounting/reports?tab=statement&customer=${r.party_id}`}>
                    {r.name}
                  </Link>
                ) : (
                  r.name
                )}
              </td>
              {AGE.map(([k]) => (
                <td key={k} className="text-right tabular-nums">
                  {Number(r.ageing[k]) ? m(r.ageing[k]) : ""}
                </td>
              ))}
              <td className="text-right tabular-nums">{Number(r.advance) ? m(r.advance) : ""}</td>
              <td className="text-right font-semibold tabular-nums">{m(r.balance)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={7} className="font-semibold">
              Total
            </td>
            <td className="text-right font-semibold tabular-nums">{m(total)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function DayEntry({ j }: { j: Journal }) {
  return (
    <>
      <tr className="bg-slate-50">
        <td className="whitespace-nowrap">{j.entry_date}</td>
        <td className="font-mono text-sm">{j.number}</td>
        <td colSpan={3} className="text-slate-600">
          {j.narration}
        </td>
      </tr>
      {(j.lines ?? []).map((ln, i) => (
        <tr key={`${j.id}-${i}`}>
          <td />
          <td />
          <td className={Number(ln.credit) ? "pl-8" : ""}>
            <span className="mr-2 font-mono text-xs">{ln.account_code}</span>
            {ln.account_name}
          </td>
          <td className="text-right tabular-nums">{Number(ln.debit) ? m(ln.debit) : ""}</td>
          <td className="text-right tabular-nums">{Number(ln.credit) ? m(ln.credit) : ""}</td>
        </tr>
      ))}
    </>
  );
}

function Running({ opening, closing, rows }: { opening: string; closing: string; rows: { key: string; on: string; number: string; text: string; debit: string; credit: string; balance: string }[] }) {
  return (
    <div className="card overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Number</th>
            <th>Details</th>
            <th className="text-right">Debit</th>
            <th className="text-right">Credit</th>
            <th className="text-right">Balance</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td colSpan={5} className="font-medium">
              Opening balance
            </td>
            <td className="text-right tabular-nums">{m(opening)}</td>
          </tr>
          {rows.map((r) => (
            <tr key={r.key}>
              <td className="whitespace-nowrap">{r.on}</td>
              <td className="font-mono text-sm">{r.number}</td>
              <td>{r.text}</td>
              <td className="text-right tabular-nums">{Number(r.debit) ? m(r.debit) : ""}</td>
              <td className="text-right tabular-nums">{Number(r.credit) ? m(r.credit) : ""}</td>
              <td className="text-right tabular-nums">{m(r.balance)}</td>
            </tr>
          ))}
          <tr>
            <td colSpan={5} className="font-semibold">
              Closing balance
            </td>
            <td className="text-right font-semibold tabular-nums">{m(closing)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function Groups({ title, groups, total }: { title: string; groups: StatementGroup[]; total: string }) {
  return (
    <div className="card overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th>{title}</th>
            <th className="text-right">₹</th>
          </tr>
        </thead>
        <tbody>
          {groups.length === 0 && (
            <tr>
              <td colSpan={2} className="text-slate-500">
                Nothing posted.
              </td>
            </tr>
          )}
          {groups.map((g) => (
            <GroupRows key={g.name} g={g} />
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td className="font-semibold">Total {title.toLowerCase()}</td>
            <td className="text-right font-semibold tabular-nums">{m(total)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function GroupRows({ g }: { g: StatementGroup }) {
  return (
    <>
      <tr className="bg-slate-50">
        <td className="font-medium text-slate-900">{g.name}</td>
        <td className="text-right font-medium tabular-nums">{m(g.amount)}</td>
      </tr>
      {g.accounts.map((a) => (
        <tr key={`${g.name}-${a.code}-${a.name}`}>
          <td className="pl-8 text-slate-600">
            {a.code && <span className="mr-2 font-mono text-xs">{a.code}</span>}
            {a.name}
          </td>
          <td className="text-right tabular-nums text-slate-600">{m(a.amount)}</td>
        </tr>
      ))}
    </>
  );
}

function Flows({ title, rows, net }: { title: string; rows: CashFlow["operating"]; net: string }) {
  return (
    <>
      <tr className="bg-slate-50">
        <td colSpan={3} className="font-medium text-slate-900">
          {title}
        </td>
      </tr>
      {rows.map((r) => (
        <tr key={`${title}-${r.group}`}>
          <td className="pl-8 text-slate-600">{r.group}</td>
          <td className="text-right tabular-nums">{Number(r.inflow) ? m(r.inflow) : ""}</td>
          <td className="text-right tabular-nums">{Number(r.outflow) ? m(r.outflow) : ""}</td>
        </tr>
      ))}
      <tr>
        <td className="pl-8 font-medium">Net cash from {title.toLowerCase()}</td>
        <td colSpan={2} className="text-right font-medium tabular-nums">
          {m(net)}
        </td>
      </tr>
    </>
  );
}

export default async function ReportsPage({ searchParams }: { searchParams: Promise<Search> }) {
  const { status, role } = await requireBooks("/app/accounting/reports");
  const advanced = !!status.features["reports.financial"];
  const sp = await searchParams;
  const tab = sp.tab ?? "customers";
  const range = new URLSearchParams();
  if (sp.date_from) range.set("date_from", sp.date_from);
  if (sp.date_to) range.set("date_to", sp.date_to);
  const q = range.toString();

  let body: React.ReactNode = null;
  if (ADVANCED.some(([k]) => k === tab) && !advanced) {
    body = (
      <div className="card card-body text-sm">
        Financial statements, the day book and year-end close come with Advanced accounting.{" "}
        <Link href="/app/billing" className="link">
          See plans
        </Link>
      </div>
    );
  } else if (tab === "pl") {
    const pl = await serverGet<ProfitAndLoss>(`/accounting/reports/profit-and-loss${q ? `?${q}` : ""}`);
    body = (
      <>
        <Range sp={sp} />
        {pl && (
          <div className="space-y-4">
            <div className="grid gap-4 lg:grid-cols-2">
              <Groups title="Income" groups={pl.income} total={pl.total_income} />
              <Groups title="Expenses" groups={pl.expenses} total={pl.total_expenses} />
            </div>
            <div className="card card-body flex items-center justify-between">
              <span className="font-semibold">{Number(pl.profit) >= 0 ? "Profit" : "Loss"} for {pl.date_from} to {pl.date_to}</span>
              <span className={`text-xl font-semibold tabular-nums ${Number(pl.profit) < 0 ? "text-red-700" : ""}`}>₹ {m(pl.profit)}</span>
            </div>
          </div>
        )}
      </>
    );
  } else if (tab === "bs") {
    const bs = await serverGet<BalanceSheet>(`/accounting/reports/balance-sheet${sp.as_of ? `?as_of=${sp.as_of}` : ""}`);
    body = (
      <>
        <form method="get" className="mb-4 flex flex-wrap items-end gap-3 text-sm">
          <input type="hidden" name="tab" value="bs" />
          <label className="field">
            <span className="label">As of</span>
            <input className="input" type="date" name="as_of" defaultValue={sp.as_of} />
          </label>
          <button type="submit" className="btn btn-secondary">
            Show
          </button>
        </form>
        {bs && (
          <div className="space-y-4">
            {!bs.balanced && <p className="alert-error">The balance sheet does not balance. Please contact support.</p>}
            <div className="grid gap-4 lg:grid-cols-2">
              <Groups title="Assets" groups={bs.assets} total={bs.total_assets} />
              <div className="space-y-4">
                <Groups title="Equity" groups={bs.equity} total={bs.total_equity} />
                <Groups title="Liabilities" groups={bs.liabilities} total={bs.total_liabilities} />
              </div>
            </div>
            <p className="hint">As of {bs.as_of}. Equity and liabilities total ₹ {m(Number(bs.total_equity) + Number(bs.total_liabilities))}.</p>
          </div>
        )}
      </>
    );
  } else if (tab === "cf") {
    const cf = await serverGet<CashFlow>(`/accounting/reports/cash-flow${q ? `?${q}` : ""}`);
    body = (
      <>
        <Range sp={sp} />
        {cf && (
          <div className="card overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{cf.date_from} to {cf.date_to}</th>
                  <th className="text-right">In</th>
                  <th className="text-right">Out</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td className="font-medium">Cash and bank at the start</td>
                  <td colSpan={2} className="text-right tabular-nums">
                    {m(cf.opening)}
                  </td>
                </tr>
                <Flows title="Operating activities" rows={cf.operating} net={cf.net_operating} />
                <Flows title="Investing activities" rows={cf.investing} net={cf.net_investing} />
                <Flows title="Financing activities" rows={cf.financing} net={cf.net_financing} />
                <tr>
                  <td className="font-semibold">Cash and bank at the end</td>
                  <td colSpan={2} className="text-right font-semibold tabular-nums">
                    {m(cf.closing)}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </>
    );
  } else if (tab === "day") {
    const day = sp.date_from ?? new Date().toISOString().slice(0, 10);
    const rows = (await serverGet<Journal[]>(`/accounting/reports/day-book?date_from=${day}&date_to=${sp.date_to ?? day}&limit=200`)) ?? [];
    body = (
      <>
        <Range sp={{ ...sp, date_from: day }} />
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Number</th>
                <th>Account</th>
                <th className="text-right">Debit</th>
                <th className="text-right">Credit</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr>
                  <td colSpan={5} className="text-slate-500">
                    Nothing posted on these days.
                  </td>
                </tr>
              )}
              {rows.map((j) => (
                <DayEntry key={j.id} j={j} />
              ))}
            </tbody>
          </table>
        </div>
      </>
    );
  } else if (tab === "year") {
    const ys = await serverGet<YearCloseStatus>("/accounting/year-close");
    body = ys ? <YearClosePanel status={ys} isOwner={role === "owner"} /> : null;
  } else if (tab === "customers" || tab === "suppliers") {
    const rows = await serverGet<PartyBalance[]>(`/accounting/${tab}/balances`);
    body = <Balances rows={rows ?? []} kind={tab} />;
  } else if (tab === "statement" && sp.customer) {
    const st = await serverGet<Statement>(`/accounting/customers/${sp.customer}/statement${q ? `?${q}` : ""}`);
    body = st ? (
      <>
        <h2 className="section-title mb-2">Statement for {st.name}</h2>
        <Range sp={sp} extra={{ customer: sp.customer }} />
        <Running
          opening={st.opening}
          closing={st.closing}
          rows={st.lines.map((l, i) => ({ key: `${i}`, on: l.on, number: l.number, text: [l.kind, l.reference].filter(Boolean).join(" · "), debit: l.debit, credit: l.credit, balance: l.balance }))}
        />
      </>
    ) : (
      <p className="alert-error">Customer not found.</p>
    );
  } else if (tab === "cash") {
    const accounts = ((await serverGet<Account[]>("/accounting/accounts")) ?? []).filter((a) => a.kind === "bank" || a.kind === "cash");
    const pick = sp.account ?? accounts[0]?.id;
    const book = pick ? await serverGet<LedgerView>(`/accounting/cash-book/${pick}${q ? `?${q}` : ""}`) : null;
    body = (
      <>
        <div className="mb-3 flex flex-wrap gap-1 text-sm">
          {accounts.map((a) => (
            <Link key={a.id} href={`/app/accounting/reports?tab=cash&account=${a.id}${q ? `&${q}` : ""}`} className={`rounded-lg border px-3 py-1.5 ${a.id === pick ? "border-brand bg-brand-soft text-brand-dark" : "border-slate-300 text-slate-600"}`}>
              {a.name}
            </Link>
          ))}
        </div>
        <Range sp={sp} extra={pick ? { account: pick } : undefined} />
        {book && (
          <Running
            opening={book.opening}
            closing={book.closing}
            rows={book.rows.map((r, i) => ({ key: `${r.entry_id}-${i}`, on: r.entry_date, number: r.number, text: r.description ?? r.narration ?? "", debit: r.debit, credit: r.credit, balance: r.balance }))}
          />
        )}
      </>
    );
  } else if (tab === "gst") {
    const g = await serverGet<GstSummary>(`/accounting/reports/gst-summary${q ? `?${q}` : ""}`);
    body = (
      <>
        <Range sp={sp} />
        {g && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-3">
              {(
                [
                  ["Output GST (on sales)", Number(g.output.cgst) + Number(g.output.sgst) + Number(g.output.igst)],
                  ["Input credit (on purchases)", Number(g.input.cgst) + Number(g.input.sgst) + Number(g.input.igst)],
                  ["Net payable", Number(g.net_payable)],
                ] as [string, number][]
              ).map(([l, v]) => (
                <div key={l} className="card card-body">
                  <p className="text-sm text-slate-500">{l}</p>
                  <p className="mt-1 text-xl font-semibold tabular-nums">₹ {m(v)}</p>
                </div>
              ))}
            </div>
            <div className="card overflow-x-auto">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>GST rate</th>
                    <th className="text-right">Taxable value</th>
                    <th className="text-right">CGST</th>
                    <th className="text-right">SGST</th>
                    <th className="text-right">IGST</th>
                  </tr>
                </thead>
                <tbody>
                  {g.output_by_rate.map((r) => (
                    <tr key={r.rate}>
                      <td>{Number(r.rate)}%</td>
                      <td className="text-right tabular-nums">{m(r.taxable)}</td>
                      <td className="text-right tabular-nums">{m(r.cgst)}</td>
                      <td className="text-right tabular-nums">{m(r.sgst)}</td>
                      <td className="text-right tabular-nums">{m(r.igst)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="hint">
              {g.date_from} to {g.date_to}. A working summary from your books, not a return. Filing-ready GSTR-1 and GSTR-3B come with the GST return engine.
            </p>
          </div>
        )}
      </>
    );
  } else if (tab === "profit") {
    const rows = (await serverGet<ProjectProfit[]>(`/accounting/reports/project-profit${q ? `?${q}` : ""}`)) ?? [];
    body = (
      <>
        <Range sp={sp} />
        <div className="card overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Project</th>
                <th className="text-right">Income</th>
                <th className="text-right">Costs</th>
                <th className="text-right">Profit</th>
                <th className="text-right">Margin</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr>
                  <td colSpan={5} className="text-slate-500">
                    Nothing posted against a project yet. Pick the project on invoices, bills and expenses to see it here.
                  </td>
                </tr>
              )}
              {rows.map((r) => (
                <tr key={r.project_id}>
                  <td>
                    <Link className="link" href={`/app/projects/${r.project_id}`}>
                      {r.name}
                    </Link>
                  </td>
                  <td className="text-right tabular-nums">{m(r.income)}</td>
                  <td className="text-right tabular-nums">{m(r.costs)}</td>
                  <td className={`text-right font-semibold tabular-nums ${Number(r.profit) < 0 ? "text-red-700" : ""}`}>{m(r.profit)}</td>
                  <td className="text-right tabular-nums">{r.margin_percent === null ? "" : `${Number(r.margin_percent).toFixed(1)}%`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </>
    );
  } else {
    const link = (name: string) => `/api/v1/accounting/reports/${name}?format=csv${q ? `&${q}` : ""}`;
    body = (
      <>
        <Range sp={{ ...sp, tab: "registers" }} />
        <ul className="card divide-y divide-slate-100">
          {(
            [
              ["sales-register", "Sales register", "Every issued invoice with GSTIN, place of supply, taxable value and tax."],
              ["purchase-register", "Purchase register", "Every supplier bill, with input credit claimed or not."],
              ["expense-register", "Expense register", "Every expense paid from bank or cash."],
            ] as [string, string, string][]
          ).map(([k, l, d]) => (
            <li key={k} className="flex items-center justify-between gap-3 px-4 py-3">
              <div>
                <p className="font-medium text-slate-900">{l}</p>
                <p className="text-sm text-slate-500">{d}</p>
              </div>
              <a href={link(k)} className="btn btn-secondary btn-sm" download>
                Download CSV
              </a>
            </li>
          ))}
        </ul>
      </>
    );
  }

  return (
    <>
      <PageHeader title="Reports" description="Who owes what, money in and out, GST and profit by project." />
      <AccountingTabs />
      <nav aria-label="Reports" className="mb-4 flex flex-wrap gap-1 text-sm">
        {[...TABS, ...(advanced ? ADVANCED : [])].map(([k, l]) => (
          <Link key={k} href={`/app/accounting/reports?tab=${k}`} aria-current={tab === k ? "page" : undefined} className={`rounded-lg border px-3 py-1.5 ${tab === k ? "border-brand bg-brand-soft text-brand-dark" : "border-slate-300 text-slate-600"}`}>
            {l}
          </Link>
        ))}
      </nav>
      {body}
    </>
  );
}

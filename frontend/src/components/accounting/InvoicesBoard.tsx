"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import Icon from "@/components/ui/Icon";
import { CURRENCIES, GST_RATES, GST_STATES, type Invoice, PAY_STATUS, moneyAlways, today } from "@/lib/accounting";
import { apiPost, describeError } from "@/lib/client";

type Option = { id: string; name: string };
type LineDraft = { description: string; hsn_sac: string; quantity: string; unit_code: string; unit_price: string; discount_percent: string; gst_rate: string };

const blank = (): LineDraft => ({ description: "", hsn_sac: "", quantity: "1", unit_code: "nos", unit_price: "", discount_percent: "", gst_rate: "18" });

export function StatusBadge({ s }: { s: Invoice["payment_status"] }) {
  const [label, cls] = PAY_STATUS[s];
  return <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${cls}`}>{label}</span>;
}

function NewInvoiceForm({ customers, projects, gstFree, onCancel }: { customers: Option[]; projects: (Option & { customer_id: string })[]; gstFree: boolean; onCancel: () => void }) {
  const router = useRouter();
  const [customer, setCustomer] = useState(customers[0]?.id ?? "");
  const [project, setProject] = useState("");
  const [date, setDate] = useState(today());
  const [due, setDue] = useState("");
  const [pos, setPos] = useState("");
  const [currency, setCurrency] = useState("INR");
  const [rate, setRate] = useState("");
  const [lut, setLut] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<LineDraft[]>([{ ...blank(), gst_rate: gstFree ? "0" : "18" }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const setLine = (i: number, k: keyof LineDraft, v: string) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)));
  const taxable = lines.reduce((s, l) => s + (Number(l.quantity) || 0) * (Number(l.unit_price) || 0) * (1 - (Number(l.discount_percent) || 0) / 100), 0);
  const tax = lines.reduce((s, l) => s + (Number(l.quantity) || 0) * (Number(l.unit_price) || 0) * (1 - (Number(l.discount_percent) || 0) / 100) * (Number(l.gst_rate) || 0) / 100, 0);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const res = await apiPost<Invoice>("/accounting/invoices", {
      customer_id: customer,
      project_id: project || null,
      invoice_date: date,
      due_date: due || null,
      place_of_supply: currency === "INR" ? pos || null : null,
      ...(currency === "INR" ? {} : { currency_code: currency, exchange_rate: rate, export_lut: lut.trim() || null }),
      notes: notes.trim() || null,
      lines: lines.map((l) => ({
        description: l.description.trim(),
        hsn_sac: l.hsn_sac.trim() || null,
        quantity: l.quantity,
        unit_code: l.unit_code,
        unit_price: l.unit_price || "0",
        discount_percent: l.discount_percent || "0",
        gst_rate: l.gst_rate,
      })),
    });
    setBusy(false);
    if (res.ok) router.push(`/app/accounting/invoices/${res.data.id}`);
    else setError(describeError(res.error));
  }

  return (
    <form onSubmit={submit} className="card card-body space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="section-title">New invoice</h2>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>
          Close
        </button>
      </div>
      {error && <p role="alert" className="alert-error">{error}</p>}
      <fieldset disabled={busy} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="field-label lg:col-span-2">
            Customer
            <select required value={customer} onChange={(e) => setCustomer(e.target.value)} className="input">
              {customers.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field-label">
            Project (optional)
            <select value={project} onChange={(e) => setProject(e.target.value)} className="input">
              <option value="">None</option>
              {projects
                .filter((p) => p.customer_id === customer)
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
            </select>
          </label>
          <label className="field-label">
            Invoice date
            <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} className="input" />
          </label>
          <label className="field-label">
            Due date
            <input type="date" value={due} min={date} onChange={(e) => setDue(e.target.value)} className="input" />
          </label>
          <label className="field-label">
            Currency
            <select value={currency} onChange={(e) => setCurrency(e.target.value)} className="input">
              {CURRENCIES.map((c) => (
                <option key={c} value={c}>
                  {c === "INR" ? "INR (rupees)" : `${c} (export)`}
                </option>
              ))}
            </select>
          </label>
          {currency !== "INR" && (
            <>
              <label className="field-label">
                Rate (₹ per {currency})
                <input required inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} className="input" />
              </label>
              <label className="field-label">
                LUT reference (exports without IGST)
                <input maxLength={40} value={lut} onChange={(e) => setLut(e.target.value)} className="input" />
              </label>
            </>
          )}
          <label className={`field-label lg:col-span-2 ${currency !== "INR" ? "hidden" : ""}`}>
            Place of supply
            <select value={pos} onChange={(e) => setPos(e.target.value)} className="input">
              <option value="">Automatic (customer GSTIN, site or your state)</option>
              <option value="97">97 · Outside India (export in rupees)</option>
              {GST_STATES.map(([c, n]) => (
                <option key={c} value={c}>
                  {c} · {n}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="overflow-x-auto">
          <table className="data-table">
            <thead>
              <tr>
                <th>Description</th>
                <th className="w-28">HSN/SAC</th>
                <th className="w-24">Qty</th>
                <th className="w-20">Unit</th>
                <th className="w-32">Rate (₹)</th>
                <th className="w-20">Disc %</th>
                <th className="w-24">GST %</th>
                <th className="w-10" />
              </tr>
            </thead>
            <tbody>
              {lines.map((l, i) => (
                <tr key={i}>
                  <td>
                    <input required aria-label={`Line ${i + 1} description`} value={l.description} onChange={(e) => setLine(i, "description", e.target.value)} maxLength={500} placeholder="Solar module 550 W" className="input mt-0" />
                  </td>
                  <td>
                    <input aria-label={`Line ${i + 1} HSN`} value={l.hsn_sac} onChange={(e) => setLine(i, "hsn_sac", e.target.value.replace(/\D/g, ""))} pattern="[0-9]{4,8}" placeholder="8541" className="input mt-0 font-mono" />
                  </td>
                  <td>
                    <input required aria-label={`Line ${i + 1} quantity`} inputMode="decimal" value={l.quantity} onChange={(e) => setLine(i, "quantity", e.target.value)} className="input mt-0 text-right" />
                  </td>
                  <td>
                    <select aria-label={`Line ${i + 1} unit`} value={l.unit_code} onChange={(e) => setLine(i, "unit_code", e.target.value)} className="input mt-0">
                      {["nos", "set", "kw", "m", "kg", "lot", "job"].map((u) => (
                        <option key={u}>{u}</option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <input required aria-label={`Line ${i + 1} rate`} inputMode="decimal" value={l.unit_price} onChange={(e) => setLine(i, "unit_price", e.target.value)} className="input mt-0 text-right" />
                  </td>
                  <td>
                    <input aria-label={`Line ${i + 1} discount`} inputMode="decimal" value={l.discount_percent} onChange={(e) => setLine(i, "discount_percent", e.target.value)} className="input mt-0 text-right" />
                  </td>
                  <td>
                    <select aria-label={`Line ${i + 1} GST`} value={l.gst_rate} disabled={gstFree} onChange={(e) => setLine(i, "gst_rate", e.target.value)} className="input mt-0">
                      {GST_RATES.map((r) => (
                        <option key={r} value={r}>
                          {r}%
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    {lines.length > 1 && (
                      <button type="button" aria-label="Remove line" className="btn btn-ghost btn-sm" onClick={() => setLines(lines.filter((_, j) => j !== i))}>
                        <Icon name="trash" className="h-4 w-4" />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines([...lines, { ...blank(), gst_rate: gstFree ? "0" : "18" }])}>
            <Icon name="plus" className="h-4 w-4" />
            Add line
          </button>
          <p className="text-sm text-slate-600">
            Taxable ₹ {moneyAlways(taxable)} · GST ₹ {moneyAlways(tax)} · <span className="font-semibold text-slate-900">About ₹ {moneyAlways(Math.round(taxable + tax))}</span>
          </p>
        </div>
        <label className="field-label">
          Notes and terms (printed on the invoice)
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={2000} rows={2} className="input" />
        </label>
        <button type="submit" className="btn btn-primary">
          Save draft
        </button>
      </fieldset>
    </form>
  );
}

export default function InvoicesBoard({
  invoices,
  customers,
  projects,
  gstFree,
  startNew,
}: {
  invoices: Invoice[];
  customers: Option[];
  projects: (Option & { customer_id: string })[];
  gstFree: boolean;
  startNew: boolean;
}) {
  const [creating, setCreating] = useState(startNew);
  const [filter, setFilter] = useState<"all" | "draft" | "open" | "paid">("all");
  const shown = invoices.filter((i) =>
    filter === "all" ? true : filter === "draft" ? i.status === "draft" : filter === "paid" ? i.payment_status === "paid" : ["unpaid", "part_paid", "overdue"].includes(i.payment_status),
  );
  return (
    <div className="space-y-4">
      {creating ? (
        customers.length ? (
          <NewInvoiceForm customers={customers} projects={projects} gstFree={gstFree} onCancel={() => setCreating(false)} />
        ) : (
          <p className="alert-error">
            Add a customer first. <Link href="/app/customers" className="link">Customers</Link>
          </p>
        )
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex gap-1 text-sm" role="radiogroup" aria-label="Show">
            {(["all", "draft", "open", "paid"] as const).map((f) => (
              <button key={f} type="button" role="radio" aria-checked={filter === f} onClick={() => setFilter(f)} className={`rounded-lg border px-3 py-1.5 capitalize ${filter === f ? "border-brand bg-brand-soft text-brand-dark" : "border-slate-300 text-slate-600"}`}>
                {f === "open" ? "Unpaid" : f}
              </button>
            ))}
          </div>
          <button type="button" className="btn btn-primary" onClick={() => setCreating(true)}>
            <Icon name="plus" className="h-4 w-4" />
            New invoice
          </button>
        </div>
      )}
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Number</th>
              <th>Customer</th>
              <th className="text-right">Total</th>
              <th className="text-right">Balance</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {shown.length === 0 && (
              <tr>
                <td colSpan={6} className="text-slate-500">
                  No invoices here yet. You can also invoice a released BOM from its project.
                </td>
              </tr>
            )}
            {shown.map((i) => (
              <tr key={i.id}>
                <td className="whitespace-nowrap">{i.invoice_date}</td>
                <td>
                  <Link href={`/app/accounting/invoices/${i.id}`} className="link font-mono text-sm">
                    {i.number ?? "Draft"}
                  </Link>
                </td>
                <td>{i.customer_name}</td>
                <td className="text-right tabular-nums">{moneyAlways(i.total)}</td>
                <td className="text-right tabular-nums">{i.status === "issued" ? moneyAlways(i.balance) : ""}</td>
                <td>
                  <StatusBadge s={i.payment_status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

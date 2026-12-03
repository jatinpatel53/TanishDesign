"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import Icon from "@/components/ui/Icon";
import { category, DOC_LABEL, money, qty, type Bom, type BomLine, type BomSummary, type DocKind, type DocumentRow, type OfferOption } from "@/lib/boms";
import type { Product, ProductPage } from "@/lib/catalogue";
import { apiCall, apiGet, apiPatch, apiPost, describeError, type Result } from "@/lib/client";

type Props = {
  projectId: string;
  revisionNumber: number;
  projectCurrency: string | null;
  canEdit: boolean;
  initialBom: Bom | null;
  boms: BomSummary[];
  initialDocs: DocumentRow[];
  canInvoice?: boolean;
};

const STATUS: Record<Bom["status"], string> = {
  draft: "bg-amber-50 text-amber-900 ring-amber-200",
  released: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  superseded: "bg-slate-100 text-slate-600 ring-slate-300",
};
const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

function source(ln: BomLine): string {
  const p = ln.provenance as { source?: string; module_count?: number; status?: string };
  if (p.source === "roof_layout") return `From the roof layout (${p.module_count} modules)`;
  if (p.source === "string_check") return `From the string check (${p.status})`;
  return "Added by hand";
}

function OfferPicker({ base, line, bom, onSaved, onClose }: { base: string; line: BomLine; bom: Bom; onSaved: (b: Bom) => void; onClose: () => void }) {
  const [offers, setOffers] = useState<OfferOption[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [manual, setManual] = useState({ price: line.manual_unit_price ?? "", currency: line.manual_currency_code ?? bom.currency_code, ref: line.manual_price_reference ?? "" });
  const [fx, setFx] = useState({ rate: line.fx_rate ?? "", src: line.fx_source ?? "" });

  useEffect(() => {
    let live = true;
    apiGet<OfferOption[]>(`${base}/lines/${line.id}/offers`).then((r) => {
      if (!live) return;
      if (r.ok) setOffers(r.data);
      else setError(describeError(r.error));
    });
    return () => {
      live = false;
    };
  }, [base, line.id]);

  async function save(body: Record<string, unknown>) {
    const r = await apiPatch<Bom>(`${base}/lines/${line.id}`, { lock_version: bom.lock_version, ...body });
    if (r.ok) {
      onSaved(r.data);
      setError(null);
    } else setError(describeError(r.error));
  }

  const chosenId = line.price_source === "tsd_inventory" ? line.tsd_item_id : line.supplier_offer_id;
  const priceCurrency = line.price?.currency_code ?? (line.price_source === "manual" ? line.manual_currency_code : offers?.find((o) => o.id === chosenId)?.currency_code);
  return (
    <div className="space-y-3 rounded-lg bg-slate-50 p-3 ring-1 ring-slate-200">
      <div className="flex items-center justify-between">
        <h4 className="text-sm font-semibold text-slate-900">Price for {line.description}</h4>
        <button type="button" onClick={onClose} aria-label="Close" className="rounded p-1 text-slate-500 hover:bg-slate-200"><Icon name="close" className="h-4 w-4" /></button>
      </div>
      {error && <p className="alert-error">{error}</p>}
      <div>
        <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Supplier offers{offers?.some((o) => o.kind === "tsd_inventory") ? " and TSD stock" : ""}</p>
        {offers === null ? (
          <p className="py-2 text-sm text-slate-500">Loading…</p>
        ) : offers.length === 0 ? (
          <p className="py-2 text-sm text-slate-500">No offers for this product. Add one under Suppliers, or type a price below.</p>
        ) : (
          <ul className="mt-1 divide-y divide-slate-200 overflow-hidden rounded-md bg-white ring-1 ring-slate-200">
            {offers.map((o) => {
              const tsd = o.kind === "tsd_inventory";
              const chosen = line.price_source === o.kind && chosenId === o.id;
              const short = tsd && o.on_hand !== null && Number(o.on_hand) < Number(line.quantity);
              return (
                <li key={`${o.kind}:${o.id}`} className={`flex flex-wrap items-center gap-3 px-3 py-2 text-sm ${chosen ? "bg-brand-soft/40" : ""}`}>
                  {tsd ? (
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-slate-900">
                        <span className="mr-1.5 rounded bg-brand-soft px-1.5 py-0.5 text-xs font-semibold text-brand-dark">TSD stock</span>
                        {o.currency_code} {money(o.unit_price)} before tax
                      </p>
                      <p className={`text-xs ${short ? "text-amber-700" : "text-slate-500"}`}>
                        {o.source} · {qty(o.on_hand ?? "0")} on hand{short ? `, ${qty(line.quantity)} needed` : ""}
                      </p>
                    </div>
                  ) : (
                  <div className="min-w-0 flex-1">
                    <p className="font-medium text-slate-900">{o.supplier_name} · {o.currency_code} {money(o.unit_price)}{o.tax_included ? " incl. tax" : ""}</p>
                    <p className="text-xs text-slate-500">
                      {o.region_code} · {o.source} · from {new Date(o.valid_from).toLocaleDateString("en-IN")}
                      {o.valid_to ? ` to ${new Date(o.valid_to).toLocaleDateString("en-IN")}` : ""}
                      {o.lead_time_days !== null ? ` · ${o.lead_time_days} days` : ""} · {o.availability_status === "unknown" ? "stock not stated" : o.availability_status.replaceAll("_", " ")}
                      {!o.current && " · starts later"}
                    </p>
                  </div>
                  )}
                  {chosen ? (
                    <span className="text-xs font-semibold text-emerald-700">Chosen</span>
                  ) : (
                    <button
                      type="button"
                      disabled={!o.current}
                      onClick={() => save(tsd ? { price_source: "tsd_inventory", tsd_item_id: o.id } : { price_source: "supplier_offer", supplier_offer_id: o.id })}
                      className="btn btn-secondary btn-sm"
                    >
                      Use
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save({ price_source: "manual", manual_unit_price: manual.price, manual_currency_code: manual.currency, manual_price_reference: manual.ref || null });
        }}
        className="grid gap-2 md:grid-cols-[1fr_6rem_2fr_auto] md:items-end"
      >
        <label><span className="field-label text-xs">Typed unit price</span><input required inputMode="decimal" value={manual.price} onChange={(e) => setManual({ ...manual, price: e.target.value })} className="input" /></label>
        <label><span className="field-label text-xs">Currency</span><input required maxLength={3} value={manual.currency} onChange={(e) => setManual({ ...manual, currency: e.target.value.toUpperCase() })} className="input" /></label>
        <label><span className="field-label text-xs">Reference (quote number, email…)</span><input required value={manual.ref} onChange={(e) => setManual({ ...manual, ref: e.target.value })} className="input" /></label>
        <button type="submit" className="btn btn-secondary">Use typed price</button>
      </form>
      {priceCurrency && priceCurrency !== bom.currency_code && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            save({ fx_rate: fx.rate, fx_source: fx.src || null });
          }}
          className="grid gap-2 sm:grid-cols-[1fr_2fr_auto] sm:items-end"
        >
          <label><span className="field-label text-xs">1 {priceCurrency} = ? {bom.currency_code}</span><input required inputMode="decimal" value={fx.rate} onChange={(e) => setFx({ ...fx, rate: e.target.value })} className="input" /></label>
          <label><span className="field-label text-xs">Rate source and date</span><input value={fx.src} onChange={(e) => setFx({ ...fx, src: e.target.value })} placeholder="e.g. RBI reference rate 30 Nov" className="input" /></label>
          <button type="submit" className="btn btn-secondary">Save rate</button>
        </form>
      )}
    </div>
  );
}

function AddItem({ onAdd, onClose }: { onAdd: (p: Product, q: string) => Promise<void>; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<Product[] | null>(null);
  const [n, setN] = useState("1");
  useEffect(() => {
    let live = true;
    const t = setTimeout(async () => {
      const params = new URLSearchParams({ limit: "30" });
      if (q.trim()) params.set("q", q.trim());
      const r = await apiGet<ProductPage>(`/catalogue/products?${params}`);
      if (live && r.ok) setItems(r.data.items);
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [q]);
  return (
    <div className="space-y-2 rounded-lg bg-slate-50 p-3 ring-1 ring-slate-200">
      <div className="flex items-end gap-2">
        <label className="flex-1"><span className="field-label text-xs">Find a product</span><input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Make, model, part number" className="input" /></label>
        <label className="w-24"><span className="field-label text-xs">Quantity</span><input inputMode="decimal" value={n} onChange={(e) => setN(e.target.value)} className="input" /></label>
        <button type="button" onClick={onClose} aria-label="Close" className="mb-0.5 rounded-lg p-2 text-slate-500 hover:bg-slate-200"><Icon name="close" className="h-4 w-4" /></button>
      </div>
      <ul className="max-h-64 divide-y divide-slate-200 overflow-y-auto rounded-md bg-white ring-1 ring-slate-200">
        {(items ?? []).map((p) => (
          <li key={p.id}>
            <button type="button" disabled={!p.current_version} onClick={() => onAdd(p, n)} className="w-full px-3 py-2 text-left text-sm hover:bg-brand-soft/40 disabled:cursor-not-allowed disabled:opacity-60">
              <span className="block font-medium text-slate-900">{p.model}</span>
              <span className="block text-xs text-slate-500">{[p.category_name, p.manufacturer?.name, p.mpn].filter(Boolean).join(" · ")}{!p.current_version && " · No approved datasheet yet"}</span>
            </button>
          </li>
        ))}
        {items?.length === 0 && <li className="px-3 py-2 text-sm text-slate-500">No products found.</li>}
      </ul>
    </div>
  );
}

function InvoiceBom({ bomId }: { bomId: string }) {
  const router = useRouter();
  const [percent, setPercent] = useState("100");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function draft() {
    setBusy(true);
    const r = await apiPost<{ id: string }>("/accounting/invoices/from-bom", { bom_id: bomId, invoice_date: new Date().toISOString().slice(0, 10), percent });
    setBusy(false);
    if (r.ok) router.push(`/app/accounting/invoices/${r.data.id}`);
    else setError(describeError(r.error));
  }
  return (
    <section className="card card-body" aria-label="Invoice">
      <h2 className="section-title">Invoice the customer</h2>
      <p className="hint">Drafts a GST invoice at this BOM&apos;s released prices and tax rates. Use a part for milestone billing, for example 30% on order.</p>
      <div className="mt-3 flex flex-wrap items-end gap-2">
        <label className="field">
          <span className="label">Part of the BOM (%)</span>
          <input className="input w-28" inputMode="decimal" value={percent} onChange={(e) => setPercent(e.target.value)} />
        </label>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={draft}>
          <Icon name="file" className="h-4 w-4" />
          {busy ? "Drafting…" : "Draft invoice"}
        </button>
      </div>
      {error && <p className="alert-error mt-3">{error}</p>}
    </section>
  );
}

function Documents({ projectId, bom, canEdit, docs, setDocs }: { projectId: string; bom: Bom; canEdit: boolean; docs: DocumentRow[]; setDocs: (d: DocumentRow[]) => void }) {
  const [busy, setBusy] = useState<DocKind | null>(null);
  const [error, setError] = useState<string | null>(null);
  const mine = docs.filter((d) => d.bom_id === bom.id);
  async function make(kind: DocKind) {
    setBusy(kind);
    const r = await apiPost<DocumentRow>(`/projects/${projectId}/boms/${bom.id}/documents`, { kind });
    setBusy(null);
    if (!r.ok) return setError(describeError(r.error));
    setError(r.data.status === "failed" ? "The document could not be made. Try again, or contact support." : null);
    setDocs([r.data, ...docs]);
  }
  async function download(d: DocumentRow) {
    const r = await apiGet<{ url: string }>(`/projects/${projectId}/documents/${d.id}/download`);
    if (r.ok) window.location.assign(r.data.url);
    else setError(describeError(r.error));
  }
  return (
    <section className="card card-body" aria-label="Documents">
      <h2 className="section-title">Documents</h2>
      <p className="hint">Made from this released BOM. Each file is kept as it was made; making it again adds a new file.</p>
      {canEdit && (
        <div className="mt-3 flex flex-wrap gap-2">
          {(Object.keys(DOC_LABEL) as DocKind[]).map((k) => (
            <button key={k} type="button" disabled={busy !== null} onClick={() => make(k)} className={k === "proposal_pdf" ? "btn btn-primary" : "btn btn-secondary"}>
              <Icon name="file" className="h-4 w-4" />
              {busy === k ? "Making…" : `Make ${DOC_LABEL[k].toLowerCase()}`}
            </button>
          ))}
        </div>
      )}
      {error && <p className="alert-error mt-3">{error}</p>}
      {mine.length > 0 && (
        <ul className="mt-4 divide-y divide-slate-100 rounded-lg ring-1 ring-slate-200">
          {mine.map((d) => (
            <li key={d.id} className="flex items-center gap-3 px-3 py-2 text-sm">
              <Icon name="file" className="h-4 w-4 text-slate-400" />
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium text-slate-900">{d.filename}</p>
                <p className="text-xs text-slate-500">{DOC_LABEL[d.kind]} · {when(d.created_at)}{d.created_by_name ? ` · ${d.created_by_name}` : ""}{d.size_bytes ? ` · ${Math.ceil(d.size_bytes / 1024)} KB` : ""}</p>
              </div>
              {d.status === "ready" ? (
                <button type="button" onClick={() => download(d)} className="btn btn-ghost btn-sm"><Icon name="download" className="h-4 w-4" /> Download</button>
              ) : (
                <span className="text-xs text-red-700">Failed</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function BomEditor(props: Props) {
  const { projectId, revisionNumber, canEdit } = props;
  const [bom, setBom] = useState<Bom | null>(props.initialBom);
  const [docs, setDocs] = useState(props.initialDocs);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pricing, setPricing] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [currency, setCurrency] = useState(props.projectCurrency ?? "");
  const [region, setRegion] = useState("");
  const [taxAll, setTaxAll] = useState("");

  const base = bom ? `/projects/${projectId}/boms/${bom.id}` : "";
  const editable = canEdit && bom?.editable;

  async function run(p: Promise<Result<Bom>>) {
    setBusy(true);
    const r = await p;
    setBusy(false);
    if (r.ok) {
      setBom(r.data);
      setError(null);
    } else {
      setError(r.error.code === "bom_has_issues" ? "Fix the items listed under “Before release”." : describeError(r.error));
      if (r.error.code === "bom_conflict") {
        const fresh = await apiGet<Bom>(base);
        if (fresh.ok) setBom(fresh.data);
      }
    }
  }

  if (!bom) {
    return (
      <div className="card card-body max-w-2xl space-y-4">
        <h2 className="section-title">Build the bill of materials</h2>
        <p className="text-sm text-slate-600">
          The modules come from the roof layout and the inverters from the newest string check, each with its exact approved datasheet. The cheapest current supplier offer is picked to start with; you can change it. You add tax rates and other items next.
        </p>
        {canEdit ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              run(apiPost<Bom>(`/projects/${projectId}/revisions/${revisionNumber}/boms`, { currency_code: currency || null, region_code: region || null }));
            }}
            className="flex flex-wrap items-end gap-3"
          >
            <label className="w-32"><span className="field-label">Currency</span><input required maxLength={3} value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} placeholder="INR" className="input" /></label>
            <label className="w-40"><span className="field-label">Price region (optional)</span><input value={region} onChange={(e) => setRegion(e.target.value.toUpperCase())} placeholder="e.g. IN-MH" className="input" /></label>
            <button type="submit" disabled={busy} className="btn btn-primary"><Icon name="box" className="h-4 w-4" />{busy ? "Building…" : "Build BOM"}</button>
          </form>
        ) : (
          <p className="text-sm text-slate-500">No BOM yet.</p>
        )}
        {error && <p className="alert-error">{error}</p>}
      </div>
    );
  }

  const blocking = bom.issues.filter((i) => i.blocking);
  return (
    <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_19rem]">
      <div className="min-w-0 space-y-6">
        <section className="card overflow-hidden" aria-label="Bill of materials">
          <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-5 py-4">
            <h2 className="section-title">BOM {bom.bom_number}</h2>
            <span className={`rounded-full px-2 py-0.5 text-xs font-semibold capitalize ring-1 ring-inset ${STATUS[bom.status]}`}>{bom.status}</span>
            <span className="text-xs text-slate-500">
              Revision {bom.revision_number} · {bom.currency_code}{bom.region_code ? ` · ${bom.region_code}` : ""}
              {bom.released_at ? ` · released ${when(bom.released_at)}${bom.released_by_name ? ` by ${bom.released_by_name}` : ""}` : ` · started ${when(bom.created_at)}`}
            </span>
            <div className="ml-auto flex flex-wrap gap-2">
              {editable && (
                <>
                  <button type="button" onClick={() => setAdding(!adding)} className="btn btn-secondary btn-sm"><Icon name="plus" className="h-4 w-4" /> Add item</button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={async () => {
                      const r = await apiCall<void>("DELETE", `${base}?lock_version=${bom.lock_version}`);
                      if (r.ok) setBom(null);
                      else setError(describeError(r.error));
                    }}
                    className="btn btn-ghost btn-sm text-red-700"
                  >
                    Discard draft
                  </button>
                </>
              )}
              {canEdit && bom.status === "released" && (
                <button type="button" disabled={busy} onClick={() => run(apiPost<Bom>(`${base}/copy`))} className="btn btn-secondary btn-sm"><Icon name="edit" className="h-4 w-4" /> Make a new version</button>
              )}
            </div>
          </div>
          {adding && editable && (
            <div className="border-b border-slate-100 p-4">
              <AddItem
                onClose={() => setAdding(false)}
                onAdd={async (p, n) => {
                  await run(apiPost<Bom>(`${base}/lines`, { lock_version: bom.lock_version, product_id: p.id, spec_version_id: p.current_version!.id, quantity: n }));
                  setAdding(false);
                }}
              />
            </div>
          )}
          {error && <p className="alert-error mx-5 mt-4">{error}</p>}
          <div className="overflow-x-auto">
            <table className="data-table [&_td]:px-3 [&_th]:px-3">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Item</th>
                  <th className="w-24">Qty</th>
                  <th>Price</th>
                  <th className="w-20 whitespace-nowrap">Tax %</th>
                  <th className="text-right">Total</th>
                  {editable && <th />}
                </tr>
              </thead>
              <tbody>
                {bom.lines.map((ln) => (
                  <LineRow
                    key={`${ln.id}-${bom.lock_version}`}
                    ln={ln}
                    bom={bom}
                    editable={!!editable}
                    pricing={pricing === ln.id}
                    onPrice={() => setPricing(pricing === ln.id ? null : ln.id)}
                    onPatch={(body) => run(apiPatch<Bom>(`${base}/lines/${ln.id}`, { lock_version: bom.lock_version, ...body }))}
                    onDelete={() => run(apiCall<Bom>("DELETE", `${base}/lines/${ln.id}?lock_version=${bom.lock_version}`))}
                    picker={<OfferPicker base={base} line={ln} bom={bom} onSaved={setBom} onClose={() => setPricing(null)} />}
                  />
                ))}
                {bom.lines.length === 0 && (
                  <tr><td colSpan={7} className="py-6 text-center text-slate-500">No lines yet. Add items from the catalogue.</td></tr>
                )}
              </tbody>
            </table>
          </div>
          {editable && bom.lines.length > 0 && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                run(apiPost<Bom>(`${base}/tax`, { lock_version: bom.lock_version, tax_rate_percent: taxAll }));
              }}
              className="flex flex-wrap items-end gap-2 border-t border-slate-100 px-5 py-3"
            >
              <label className="w-36"><span className="field-label text-xs">Tax rate for every line (%)</span><input required inputMode="decimal" value={taxAll} onChange={(e) => setTaxAll(e.target.value)} className="input" /></label>
              <button type="submit" disabled={busy} className="btn btn-secondary">Apply to all</button>
              <span className="hint pb-2">No rate is assumed. Check the GST rate for each item.</span>
            </form>
          )}
        </section>
        {bom.status !== "draft" && <Documents projectId={projectId} bom={bom} canEdit={canEdit} docs={docs} setDocs={setDocs} />}
        {bom.status === "released" && props.canInvoice && <InvoiceBom bomId={bom.id} />}
      </div>

      <aside className="space-y-6">
        <section className="card card-body" aria-label="Totals">
          <h2 className="section-title">Totals</h2>
          <dl className="mt-3 space-y-2 text-sm">
            <div className="flex justify-between"><dt className="text-slate-500">Net</dt><dd>{bom.currency_code} {money(bom.totals.net)}</dd></div>
            {Object.entries(bom.totals.tax_by_rate).map(([r, v]) => (
              <div key={r} className="flex justify-between"><dt className="text-slate-500">Tax at {r}%</dt><dd>{money(v)}</dd></div>
            ))}
            <div className="flex justify-between border-t border-slate-200 pt-2 text-base font-semibold"><dt>Total</dt><dd>{bom.currency_code} {money(bom.totals.gross)}</dd></div>
          </dl>
          {bom.totals.priced_lines < bom.totals.lines && <p className="hint mt-2">{bom.totals.lines - bom.totals.priced_lines} line(s) not priced yet.</p>}
        </section>
        {bom.status === "draft" && (
          <section className="card card-body" aria-label="Before release">
            <h2 className="section-title">Before release</h2>
            {blocking.length === 0 ? (
              <p className="mt-2 flex items-center gap-2 text-sm text-emerald-700"><Icon name="check" className="h-4 w-4" /> Ready to release</p>
            ) : (
              <ul className="mt-2 space-y-2 text-sm text-slate-700">
                {blocking.map((i, n) => (
                  <li key={`${i.code}-${n}`} className="flex gap-2"><Icon name="alert" className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />{i.message}</li>
                ))}
              </ul>
            )}
            {blocking.some((i) => i.code.startsWith("string_check")) && (
              <Link href={`/app/projects/${projectId}/checks?revision=${revisionNumber}`} className="link mt-2 inline-block text-sm">Open string check</Link>
            )}
            {canEdit && (
              <button type="button" disabled={busy || blocking.length > 0} onClick={() => run(apiPost<Bom>(`${base}/release`, { lock_version: bom.lock_version }))} className="btn btn-primary mt-4 w-full">
                <Icon name="shield" className="h-4 w-4" /> Release BOM
              </button>
            )}
            <p className="hint mt-2">Release freezes every price, tax rate and datasheet version. To change it later you make a new version.</p>
          </section>
        )}
        {props.boms.length > 1 && (
          <section className="card card-body" aria-label="BOM history">
            <h2 className="section-title">All BOMs</h2>
            <ul className="mt-2 space-y-1 text-sm">
              {props.boms.map((b) => (
                <li key={b.id}>
                  <Link href={`/app/projects/${projectId}/bom?revision=${b.revision_number}&bom=${b.id}`} className={`flex justify-between rounded px-2 py-1 hover:bg-slate-50 ${b.id === bom.id ? "bg-brand-soft/40" : ""}`}>
                    <span>Rev {b.revision_number} · BOM {b.bom_number} <span className="text-xs capitalize text-slate-500">{b.status}</span></span>
                    <span className="text-slate-500">{b.gross ? money(b.gross) : ""}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        )}
      </aside>
    </div>
  );
}

function LineRow({ ln, bom, editable, pricing, onPrice, onPatch, onDelete, picker }: { ln: BomLine; bom: Bom; editable: boolean; pricing: boolean; onPrice: () => void; onPatch: (b: Record<string, unknown>) => void; onDelete: () => void; picker: React.ReactNode }) {
  const [q, setQ] = useState(qty(ln.quantity));
  const [tax, setTax] = useState(ln.tax_rate_percent ? String(Number(ln.tax_rate_percent)) : "");
  const p = ln.price;
  const flagged = bom.issues.filter((i) => i.line_id === ln.id);
  return (
    <>
      <tr>
        <td className="text-slate-500">{ln.position}</td>
        <td className="min-w-52">
          <p className="font-medium text-slate-900">{ln.description}</p>
          <p className="text-xs text-slate-500">
            {category(ln.category_code)} · {source(ln)}
            {ln.hsn_code ? ` · HSN ${ln.hsn_code}` : ""}
            {ln.spec_version_status !== "approved" && bom.status === "draft" && <span className="text-amber-700"> · datasheet v{ln.spec_version_number} is {ln.spec_version_status}</span>}
          </p>
          {flagged.map((i) => <p key={i.code} className="text-xs text-amber-700">{i.message.split(": ").slice(1).join(": ") || i.message}</p>)}
        </td>
        <td>
          {editable ? (
            <input aria-label={`Quantity for line ${ln.position}`} inputMode="decimal" value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => q !== qty(ln.quantity) && onPatch({ quantity: q })} className="input mt-0 w-20" />
          ) : (
            `${qty(ln.quantity)} ${ln.unit_code}`
          )}
        </td>
        <td>
          {p ? (
            <>
              <p>{bom.currency_code} {money(p.unit_net)} <span className="text-xs text-slate-500">/ {ln.unit_code}</span></p>
              <p className="max-w-40 truncate text-xs text-slate-500" title={p.reference ?? ""}>{p.reference}{p.tax_included ? " · incl. tax" : ""}{p.fx_rate ? ` · ${p.currency_code} @ ${Number(p.fx_rate)}` : ""}</p>
            </>
          ) : (
            ln.quoted ? (
              <>
                <p>{ln.quoted.currency_code} {money(ln.quoted.unit_price)} <span className="text-xs text-slate-500">/ {ln.unit_code}{ln.quoted.tax_included ? " incl. tax" : ""}</span></p>
                <p className="max-w-40 truncate text-xs text-slate-500" title={ln.quoted.reference ?? ""}>{ln.quoted.reference}</p>
              </>
            ) : (
              <p className="text-xs text-amber-700">No price chosen</p>
            )
          )}
          {editable && <button type="button" onClick={onPrice} className="link text-xs">{pricing ? "Close" : "Change price"}</button>}
        </td>
        <td>
          {editable ? (
            <input aria-label={`Tax rate for line ${ln.position}`} inputMode="decimal" value={tax} onChange={(e) => setTax(e.target.value)} onBlur={() => tax !== "" && tax !== String(Number(ln.tax_rate_percent ?? NaN)) && onPatch({ tax_rate_percent: tax })} placeholder="%" className="input mt-0 w-20" />
          ) : (
            `${Number(ln.tax_rate_percent ?? 0)}%`
          )}
        </td>
        <td className="whitespace-nowrap text-right font-medium">{p ? money(p.gross) : "–"}</td>
        {editable && (
          <td><button type="button" onClick={onDelete} aria-label={`Remove line ${ln.position}`} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-red-600"><Icon name="trash" className="h-4 w-4" /></button></td>
        )}
      </tr>
      {pricing && editable && (
        <tr><td colSpan={7} className="bg-white"><div className="w-0 min-w-full">{picker}</div></td></tr>
      )}
    </>
  );
}

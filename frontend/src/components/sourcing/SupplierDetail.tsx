"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import SupplierForm from "@/components/sourcing/SupplierForm";
import { apiPatch, describeError } from "@/lib/client";
import { AVAILABILITY_LABEL, formatPrice, shortDate, type Offer, type Supplier } from "@/lib/sourcing";

type Props = { supplier: Supplier; offers: Offer[]; canEdit: boolean };

export default function SupplierDetail({ supplier, offers, canEdit }: Props) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const s = supplier;

  async function toggle() {
    setError(null);
    const res = await apiPatch(`/sourcing/suppliers/${s.id}`, { status: s.status === "active" ? "inactive" : "active" });
    if (!res.ok) return setError(describeError(res.error));
    router.refresh();
  }

  const rows: [string, string | null][] = [
    ["Country", s.country_code],
    ["GSTIN", s.gstin],
    ["Email", s.contact_email],
    ["Phone", s.phone],
    ["Website", s.website_url],
  ];

  return (
    <>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold">{s.name}</h1>
        {s.scope === "global" && <span className="rounded bg-sky-100 px-1.5 py-0.5 text-xs text-sky-800">Platform supplier, read only</span>}
        {s.status === "inactive" && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">Inactive</span>}
      </div>
      {error && <p role="alert" className="mt-3 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

      {editing ? (
        <div className="mt-6">
          <SupplierForm
            supplier={s}
            onSaved={() => {
              setEditing(false);
              router.refresh();
            }}
            onCancel={() => setEditing(false)}
          />
        </div>
      ) : (
        <section className="mt-6">
          <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
            {rows.map(([label, value]) => (
              <div key={label}>
                <dt className="text-slate-500">{label}</dt>
                <dd className={value ? "font-medium break-all" : "text-slate-400"}>{value ?? "—"}</dd>
              </div>
            ))}
          </dl>
          {s.notes && <p className="mt-3 whitespace-pre-line text-sm text-slate-700">{s.notes}</p>}
          {canEdit && (
            <div className="mt-3 flex gap-4 text-sm">
              <button type="button" onClick={() => setEditing(true)} className="text-brand hover:underline">Edit details</button>
              <button type="button" onClick={toggle} className="text-slate-600 hover:underline">
                {s.status === "active" ? "Mark inactive" : "Mark active"}
              </button>
            </div>
          )}
        </section>
      )}

      <section className="mt-10">
        <h2 className="text-lg font-semibold">Current prices</h2>
        {offers.length === 0 ? (
          <p className="mt-3 text-slate-600">No current prices from this supplier. Add them from a product&apos;s catalogue page.</p>
        ) : (
          <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  <th scope="col" className="px-4 py-2 font-medium">Product</th>
                  <th scope="col" className="px-4 py-2 font-medium">Region</th>
                  <th scope="col" className="px-4 py-2 font-medium">Unit price</th>
                  <th scope="col" className="px-4 py-2 font-medium">Availability</th>
                  <th scope="col" className="px-4 py-2 font-medium">Valid until</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {offers.map((o) => (
                  <tr key={o.id}>
                    <td className="px-4 py-2">
                      <Link href={`/app/catalogue/${o.product.id}`} className="text-brand hover:underline">
                        {[o.product.manufacturer_name, o.product.model].filter(Boolean).join(" ")}
                      </Link>
                    </td>
                    <td className="px-4 py-2">{o.region_code}</td>
                    <td className="px-4 py-2 font-medium">
                      {formatPrice(o.unit_price, o.currency_code)}
                      <span className="ml-1 text-xs font-normal text-slate-500">{o.tax_included ? "incl. tax" : "excl. tax"}</span>
                    </td>
                    <td className="px-4 py-2">{AVAILABILITY_LABEL[o.availability_status] ?? o.availability_status}</td>
                    <td className="px-4 py-2">{shortDate(o.valid_to) ?? "No end date"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

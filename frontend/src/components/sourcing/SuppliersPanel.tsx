"use client";

import Link from "next/link";
import { useState } from "react";

import SupplierForm from "@/components/sourcing/SupplierForm";
import type { Supplier } from "@/lib/sourcing";

export default function SuppliersPanel({ suppliers, canEdit }: { suppliers: Supplier[]; canEdit: boolean }) {
  const [items, setItems] = useState(suppliers);
  const [adding, setAdding] = useState(false);
  const [showInactive, setShowInactive] = useState(false);
  const shown = items.filter((s) => showInactive || s.status === "active");
  const inactive = items.length - items.filter((s) => s.status === "active").length;

  return (
    <div className="mt-6 space-y-6">
      {canEdit &&
        (adding ? (
          <SupplierForm
            onSaved={(s) => {
              setItems((prev) => [...prev, s].sort((a, b) => a.name.localeCompare(b.name)));
              setAdding(false);
            }}
            onCancel={() => setAdding(false)}
          />
        ) : (
          <button type="button" onClick={() => setAdding(true)} className="rounded-md bg-brand px-3 py-2 text-sm font-medium text-white hover:opacity-90">
            Add supplier
          </button>
        ))}

      {shown.length === 0 ? (
        <p className="text-slate-600">{canEdit ? "No suppliers yet. Add the companies you buy from." : "No suppliers yet."}</p>
      ) : (
        <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200">
          {shown.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <div>
                <Link href={`/app/suppliers/${s.id}`} className="font-medium text-brand hover:underline">{s.name}</Link>
                {s.scope === "global" && <span className="ml-2 rounded bg-sky-100 px-1.5 py-0.5 text-xs text-sky-800">Platform</span>}
                {s.status === "inactive" && <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">Inactive</span>}
                <p className="text-sm text-slate-500">
                  {[s.country_code, s.gstin && `GSTIN ${s.gstin}`, s.phone, s.contact_email].filter(Boolean).join(" · ") || "No contact details"}
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}
      {inactive > 0 && (
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
          Show {inactive} inactive
        </label>
      )}
    </div>
  );
}

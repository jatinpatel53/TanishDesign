"use client";

import { useEffect, useState } from "react";

import { apiGet } from "@/lib/client";
import type { ProductRef } from "@/lib/market";

/** Search the released shared catalogue. `path` is the supplier or company search endpoint. */
export default function ProductPicker({
  path,
  onPick,
  exclude = [],
  label = "Find a product",
}: {
  path: string;
  onPick: (p: ProductRef) => void;
  exclude?: string[];
  label?: string;
}) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<ProductRef[]>([]);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const t = setTimeout(async () => {
      const res = await apiGet<ProductRef[]>(`${path}?limit=20${q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ""}`);
      if (res.ok) setItems(res.data);
    }, 250);
    return () => clearTimeout(t);
  }, [q, open, path]);

  const shown = items.filter((p) => !exclude.includes(p.id));
  return (
    <div className="relative">
      <label className="field-label">
        {label}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          placeholder="Brand, model or part number"
          className="input"
        />
      </label>
      {open && shown.length > 0 && (
        <ul className="absolute z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-slate-200 bg-white text-sm shadow-lg">
          {shown.map((p) => (
            <li key={p.id}>
              <button
                type="button"
                className="block w-full px-3 py-2 text-left hover:bg-slate-50"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => {
                  onPick(p);
                  setQ("");
                  setOpen(false);
                }}
              >
                <span className="font-medium text-slate-900">{p.description}</span>
                {p.hsn_code && <span className="ml-2 text-xs text-slate-500">HSN {p.hsn_code}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

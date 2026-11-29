"use client";

import { useEffect, useState } from "react";

import Icon from "@/components/ui/Icon";
import { apiGet, describeError } from "@/lib/client";
import type { Product, ProductDetail, ProductPage } from "@/lib/catalogue";
import type { ModuleSpec } from "@/lib/design";

/** Search the PV modules in the catalogue and pick one with an approved datasheet. The server
 * re-reads the size and power from that datasheet version on every save. */
export default function ModulePicker({ onPick, onClose }: { onPick: (m: ModuleSpec) => void; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<Product[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const t = setTimeout(async () => {
      const params = new URLSearchParams({ category: "pv_module", limit: "30" });
      if (q.trim()) params.set("q", q.trim());
      const res = await apiGet<ProductPage>(`/catalogue/products?${params}`);
      if (!live) return;
      if (res.ok) {
        setItems(res.data.items);
        setError(null);
      } else setError(describeError(res.error));
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [q]);

  async function pick(p: Product) {
    if (!p.current_version) return;
    setBusy(p.id);
    const res = await apiGet<ProductDetail>(`/catalogue/products/${p.id}`);
    setBusy(null);
    if (!res.ok) return setError(describeError(res.error));
    const v = res.data.versions.find((x) => x.id === p.current_version!.id);
    const s = v?.specification ?? {};
    const a = Number(s.length_mm), b = Number(s.width_mm), w = Number(s.pmax_w);
    if (!(a > 0 && b > 0)) return setError("This module's datasheet has no length or width.");
    onPick({
      product_id: p.id,
      spec_version_id: p.current_version.id,
      name: `${[p.manufacturer?.name, p.model].filter(Boolean).join(" ")} (v${p.current_version.version_number})`,
      length_m: Math.max(a, b) / 1000,
      width_m: Math.min(a, b) / 1000,
      power_w: w > 0 ? w : null,
    });
  }

  return (
    <div className="space-y-2 rounded-lg bg-slate-50 p-2 ring-1 ring-slate-200">
      <div className="flex items-center gap-2">
        <div className="relative flex-1">
          <Icon name="search" className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search make, model or part number" aria-label="Search modules" className="input pl-8" />
        </div>
        <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-2 text-slate-500 hover:bg-slate-200">
          <Icon name="close" className="h-4 w-4" />
        </button>
      </div>
      {error && <p className="text-xs text-red-700">{error}</p>}
      {items === null ? (
        <p className="px-1 py-2 text-sm text-slate-500">Loading…</p>
      ) : items.length === 0 ? (
        <p className="px-1 py-2 text-sm text-slate-500">No PV modules found. Add them under Products, or use a generic size.</p>
      ) : (
        <ul className="max-h-64 divide-y divide-slate-200 overflow-y-auto rounded-md bg-white ring-1 ring-slate-200">
          {items.map((p) => (
            <li key={p.id}>
              <button
                type="button"
                disabled={!p.current_version || busy !== null}
                onClick={() => pick(p)}
                className="w-full px-3 py-2 text-left text-sm hover:bg-brand-soft/40 disabled:cursor-not-allowed disabled:opacity-60"
              >
                <span className="block font-medium text-slate-900">{p.model}</span>
                <span className="block text-xs text-slate-500">
                  {[p.manufacturer?.name, p.mpn].filter(Boolean).join(" · ")}
                  {!p.current_version && " · No approved datasheet yet"}
                  {busy === p.id && " · Loading…"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

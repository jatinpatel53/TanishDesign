"use client";

import Link from "next/link";
import { useState } from "react";

import SiteCard from "@/components/crm/SiteCard";
import EmptyState from "@/components/ui/EmptyState";
import { apiGet, describeError } from "@/lib/client";
import type { SitePage } from "@/lib/crm";

export default function SiteList({ initial, query, filtered }: { initial: SitePage; query: string; filtered: boolean }) {
  const [items, setItems] = useState(initial.items);
  const [cursor, setCursor] = useState(initial.next_cursor);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function more() {
    if (!cursor) return;
    setBusy(true);
    setError(null);
    const params = new URLSearchParams(query);
    params.set("cursor", cursor);
    const res = await apiGet<SitePage>(`/sites?${params}`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setItems((prev) => [...prev, ...res.data.items]);
    setCursor(res.data.next_cursor);
  }

  if (items.length === 0) {
    return (
      <div className="mt-6">
        <EmptyState
          icon="map"
          title={filtered ? "No matching sites" : "No sites yet"}
          action={!filtered ? <Link href="/app/customers" className="btn btn-secondary">Go to customers</Link> : undefined}
        >
          {filtered ? "Try another name, city, PIN code or consumer number." : "Sites are added from a customer's page, usually after the site survey."}
        </EmptyState>
      </div>
    );
  }
  return (
    <div className="mt-6">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {items.map((s) => (
          <div key={s.id} className="card">
            <SiteCard site={s} showCustomer />
          </div>
        ))}
      </div>
      {error && <p role="alert" className="alert-error mt-3">{error}</p>}
      {cursor && (
        <button type="button" onClick={more} disabled={busy} className="btn btn-secondary mt-4">
          {busy ? "Loading…" : "Show more"}
        </button>
      )}
    </div>
  );
}

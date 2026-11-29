"use client";

import Link from "next/link";
import { useState } from "react";

import CustomerTypeBadge from "@/components/crm/CustomerTypeBadge";
import EmptyState from "@/components/ui/EmptyState";
import Icon from "@/components/ui/Icon";
import { apiGet, describeError } from "@/lib/client";
import { cityLine, type CustomerPage } from "@/lib/crm";

type Props = { initial: CustomerPage; query: string; filtered: boolean; canEdit: boolean };

export default function CustomerList({ initial, query, filtered, canEdit }: Props) {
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
    const res = await apiGet<CustomerPage>(`/customers?${params}`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setItems((prev) => [...prev, ...res.data.items]);
    setCursor(res.data.next_cursor);
  }

  if (items.length === 0) {
    return (
      <div className="mt-6">
        <EmptyState
          icon="building"
          title={filtered ? "No matching customers" : "No customers yet"}
          action={
            !filtered && canEdit ? (
              <Link href="/app/customers/new" className="btn btn-primary">
                <Icon name="plus" className="h-4 w-4" />
                Add your first customer
              </Link>
            ) : undefined
          }
        >
          {filtered
            ? "Try another name, phone number, email or city."
            : "Keep every homeowner, business and institution you quote for in one place, with their contacts."}
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="mt-6">
      <div className="card overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">Customer</th>
              <th scope="col">Main contact</th>
              <th scope="col">Phone and email</th>
              <th scope="col">Location</th>
            </tr>
          </thead>
          <tbody>
            {items.map((c) => (
              <tr key={c.id}>
                <td>
                  <Link href={`/app/customers/${c.id}`} className="link font-medium">
                    {c.name}
                  </Link>
                  <div className="mt-1 flex items-center gap-2">
                    <CustomerTypeBadge type={c.customer_type} />
                    {c.status === "archived" && <span className="text-xs text-slate-500">Archived</span>}
                  </div>
                </td>
                <td>{c.primary_contact ?? <span className="text-slate-400">Not added</span>}</td>
                <td className="text-slate-600">
                  {c.phone && <div>{c.phone}</div>}
                  {c.email && <div className="truncate">{c.email}</div>}
                  {!c.phone && !c.email && <span className="text-slate-400">Not added</span>}
                </td>
                <td className="text-slate-600">{cityLine(c) || <span className="text-slate-400">Not added</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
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

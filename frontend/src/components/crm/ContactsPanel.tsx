"use client";

import { useState, type FormEvent } from "react";

import Icon from "@/components/ui/Icon";
import { apiCall, describeError } from "@/lib/client";
import type { Contact } from "@/lib/crm";

type Props = { customerId: string; initial: Contact[]; canEdit: boolean };

function sortContacts(list: Contact[]): Contact[] {
  return [...list].sort((a, b) => Number(b.is_primary) - Number(a.is_primary) || a.name.localeCompare(b.name));
}

function ContactForm({ contact, busy, onSubmit, onCancel }: { contact?: Contact; busy: boolean; onSubmit: (body: Record<string, string | null>) => void; onCancel: () => void }) {
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const body: Record<string, string | null> = {};
    for (const f of ["name", "designation", "phone", "email"] as const) {
      const v = String(data.get(f) ?? "").trim();
      if (contact) {
        if ((v || null) !== (contact[f] ?? null)) body[f] = v || null;
      } else if (v) body[f] = v;
    }
    onSubmit(body);
  }
  return (
    <form onSubmit={submit} className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2">
      <label className="field-label">
        Name
        <input name="name" required maxLength={200} defaultValue={contact?.name} className="input" autoFocus />
      </label>
      <label className="field-label">
        Designation
        <input name="designation" maxLength={100} defaultValue={contact?.designation ?? ""} className="input" />
      </label>
      <label className="field-label">
        Phone
        <input name="phone" type="tel" maxLength={40} defaultValue={contact?.phone ?? ""} className="input" />
      </label>
      <label className="field-label">
        Email
        <input name="email" type="email" maxLength={320} defaultValue={contact?.email ?? ""} className="input" />
      </label>
      <div className="flex gap-2 sm:col-span-2">
        <button type="submit" disabled={busy} className="btn btn-primary btn-sm">
          {busy ? "Saving…" : contact ? "Save contact" : "Add contact"}
        </button>
        <button type="button" onClick={onCancel} className="btn btn-secondary btn-sm">
          Cancel
        </button>
      </div>
    </form>
  );
}

export default function ContactsPanel({ customerId, initial, canEdit }: Props) {
  const [contacts, setContacts] = useState(sortContacts(initial));
  const [mode, setMode] = useState<"idle" | "add" | string>("idle");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const base = `/customers/${customerId}/contacts`;

  async function run<T>(method: string, path: string, body?: unknown): Promise<T | null> {
    setBusy(true);
    setError(null);
    const res = await apiCall<T>(method, path, body);
    setBusy(false);
    if (!res.ok) {
      setError(describeError(res.error));
      return null;
    }
    return res.data;
  }

  async function add(body: Record<string, string | null>) {
    const k = await run<Contact>("POST", base, body);
    if (!k) return;
    setContacts((prev) => sortContacts([...prev.map((c) => (k.is_primary ? { ...c, is_primary: false } : c)), k]));
    setMode("idle");
  }

  async function edit(id: string, body: Record<string, string | null>) {
    if (Object.keys(body).length === 0) return setMode("idle");
    const k = await run<Contact>("PATCH", `${base}/${id}`, body);
    if (!k) return;
    setContacts((prev) => sortContacts(prev.map((c) => (c.id === id ? k : c))));
    setMode("idle");
  }

  async function makePrimary(id: string) {
    const k = await run<Contact>("PATCH", `${base}/${id}`, { is_primary: true });
    if (!k) return;
    setContacts((prev) => sortContacts(prev.map((c) => (c.id === id ? k : { ...c, is_primary: false }))));
  }

  async function remove(c: Contact) {
    if (!window.confirm(`Remove ${c.name} from this customer's contacts?`)) return;
    const ok = await run<void>("DELETE", `${base}/${c.id}`);
    if (ok === null) return;
    setContacts((prev) => {
      const rest = prev.filter((x) => x.id !== c.id);
      if (c.is_primary && rest.length && !rest.some((x) => x.is_primary)) rest[0] = { ...rest[0], is_primary: true };
      return sortContacts(rest);
    });
  }

  return (
    <section className="card">
      <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div>
          <h2 className="section-title">Contacts</h2>
          <p className="hint">The people you speak to. The main contact appears on proposals.</p>
        </div>
        {canEdit && mode !== "add" && (
          <button type="button" onClick={() => setMode("add")} className="btn btn-secondary btn-sm shrink-0 whitespace-nowrap">
            <Icon name="plus" className="h-4 w-4" />
            Add contact
          </button>
        )}
      </div>
      <div className="space-y-3 p-5">
        {error && <p role="alert" className="alert-error">{error}</p>}
        {mode === "add" && <ContactForm busy={busy} onSubmit={add} onCancel={() => setMode("idle")} />}
        {contacts.length === 0 && mode !== "add" && <p className="text-sm text-slate-500">No contacts yet.</p>}
        <ul className="divide-y divide-slate-100">
          {contacts.map((c) =>
            mode === c.id ? (
              <li key={c.id} className="py-3">
                <ContactForm contact={c} busy={busy} onSubmit={(b) => edit(c.id, b)} onCancel={() => setMode("idle")} />
              </li>
            ) : (
              <li key={c.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
                <div className="flex min-w-0 gap-3">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-500">
                    <Icon name="user" className="h-4 w-4" />
                  </span>
                  <div className="min-w-0">
                    <p className="font-medium text-slate-900">
                      {c.name}
                      {c.is_primary && (
                        <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-brand-soft px-2 py-0.5 text-xs font-medium text-brand">
                          <Icon name="star" className="h-3 w-3" />
                          Main contact
                        </span>
                      )}
                    </p>
                    {c.designation && <p className="text-sm text-slate-500">{c.designation}</p>}
                    <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm">
                      {c.phone && (
                        <a href={`tel:${c.phone.replace(/[^0-9+]/g, "")}`} className="link inline-flex items-center gap-1">
                          <Icon name="phone" className="h-3.5 w-3.5" />
                          {c.phone}
                        </a>
                      )}
                      {c.email && (
                        <a href={`mailto:${c.email}`} className="link inline-flex items-center gap-1">
                          <Icon name="mail" className="h-3.5 w-3.5" />
                          {c.email}
                        </a>
                      )}
                    </div>
                  </div>
                </div>
                {canEdit && (
                  <div className="flex gap-1">
                    {!c.is_primary && (
                      <button type="button" disabled={busy} onClick={() => makePrimary(c.id)} className="btn btn-ghost btn-sm">
                        Make main
                      </button>
                    )}
                    <button type="button" onClick={() => setMode(c.id)} className="btn btn-ghost btn-sm" aria-label={`Edit ${c.name}`}>
                      <Icon name="edit" className="h-4 w-4" />
                    </button>
                    <button type="button" disabled={busy} onClick={() => remove(c)} className="btn btn-ghost btn-sm text-red-600" aria-label={`Remove ${c.name}`}>
                      <Icon name="trash" className="h-4 w-4" />
                    </button>
                  </div>
                )}
              </li>
            ),
          )}
        </ul>
      </div>
    </section>
  );
}

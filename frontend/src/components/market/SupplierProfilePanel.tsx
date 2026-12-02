"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPatch, describeError } from "@/lib/client";
import { type Profile, SUPPLIER_LABEL, SUPPLIER_TONE, badge } from "@/lib/market";

/** Approval status, and the company details buyers and Tanish Solar Design rely on. */
export default function SupplierProfilePanel({ profile, canEdit }: { profile: Profile; canEdit: boolean }) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function save(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const f = Object.fromEntries(new FormData(e.currentTarget).entries()) as Record<string, string>;
    const body: Record<string, string | null> = {
      legal_name: f.legal_name.trim(),
      contact_email: f.contact_email.trim(),
      contact_phone: f.contact_phone.trim(),
      address: f.address.trim(),
      about: f.about.trim() || null,
    };
    if (profile.status !== "approved") body.gstin = f.gstin.trim().toUpperCase();
    const res = await apiPatch<Profile>("/market/supplier/profile", body);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setEditing(false);
    setNotice(profile.status === "rejected" ? "Saved and sent back to Tanish Solar Design for review." : "Saved.");
    router.refresh();
  }

  const banner =
    profile.status === "pending"
      ? "Tanish Solar Design is checking your details. You can prepare your products and prices once you are approved; we usually reply within two working days."
      : profile.status === "rejected"
        ? "Tanish Solar Design needs changes before you can sell. Correct your details below and save to send them back for review."
        : profile.status === "suspended"
          ? "Selling is paused for your account. Finish your open orders, and contact Tanish Solar Design support."
          : profile.payout_ready
            ? "You are approved and set up to receive payouts."
            : "You are approved. Tanish Solar Design will contact you to set up your payout account (bank and KYC through Razorpay) before your first payout.";

  return (
    <section className="card">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-6 py-4">
        <div>
          <h2 className="section-title">Supplier account</h2>
          <p className="mt-1 text-sm text-slate-600">{banner}</p>
          {profile.review_note && profile.status !== "approved" && (
            <p className="mt-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">Note from Tanish Solar Design: {profile.review_note}</p>
          )}
        </div>
        <span className={`${badge} ${SUPPLIER_TONE[profile.status]}`}>{SUPPLIER_LABEL[profile.status]}</span>
      </div>
      {error && <p role="alert" className="alert-error mx-6 mt-4">{error}</p>}
      {notice && <p role="status" className="alert-success mx-6 mt-4">{notice}</p>}
      {!editing ? (
        <dl className="grid gap-x-6 gap-y-3 px-6 py-4 text-sm sm:grid-cols-2">
          {[
            ["Legal name", profile.legal_name],
            ["GSTIN", profile.gstin],
            ["Email", profile.contact_email],
            ["Phone", profile.contact_phone],
            ["Address", profile.address],
            ["What you sell", profile.about ?? "—"],
          ].map(([k, v]) => (
            <div key={k}>
              <dt className="text-slate-500">{k}</dt>
              <dd className="whitespace-pre-line text-slate-900">{v}</dd>
            </div>
          ))}
          {canEdit && (
            <div className="sm:col-span-2">
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditing(true)}>
                Edit details
              </button>
            </div>
          )}
        </dl>
      ) : (
        <form onSubmit={save} className="grid gap-4 px-6 py-4 sm:grid-cols-2">
          <fieldset disabled={busy} className="contents">
            <label className="field-label">
              Legal name
              <input name="legal_name" required defaultValue={profile.legal_name} className="input" />
            </label>
            <label className="field-label">
              GSTIN
              <input
                name="gstin"
                required
                defaultValue={profile.gstin}
                readOnly={profile.status === "approved"}
                className="input font-mono uppercase read-only:bg-slate-50"
              />
              {profile.status === "approved" && <span className="hint block">Checked at approval. Contact support to change it.</span>}
            </label>
            <label className="field-label">
              Email
              <input name="contact_email" type="email" required defaultValue={profile.contact_email} className="input" />
            </label>
            <label className="field-label">
              Phone
              <input name="contact_phone" required defaultValue={profile.contact_phone} className="input" />
            </label>
            <label className="field-label sm:col-span-2">
              Address
              <textarea name="address" required rows={2} defaultValue={profile.address} className="input" />
            </label>
            <label className="field-label sm:col-span-2">
              What you sell
              <textarea name="about" rows={2} defaultValue={profile.about ?? ""} className="input" />
            </label>
            <div className="flex gap-2 sm:col-span-2">
              <button type="submit" className="btn btn-primary">
                {busy ? "Saving…" : "Save"}
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => setEditing(false)}>
                Cancel
              </button>
            </div>
          </fieldset>
        </form>
      )}
    </section>
  );
}

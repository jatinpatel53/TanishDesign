"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import Icon from "@/components/ui/Icon";
import type { Branding } from "@/lib/boms";
import { apiCall, describeError } from "@/lib/client";
import { uploadFile } from "@/lib/upload";

const HEX = /^#[0-9A-Fa-f]{6}$/;
const DEFAULT_PRIMARY = "#0F766E";
const DEFAULT_ACCENT = "#F59E0B";

type Props = { initial: Branding | null; orgName: string; canEdit: boolean };

const blank = (v: string) => (v.trim() === "" ? null : v.trim());

export default function BrandingForm({ initial, orgName, canEdit }: Props) {
  const router = useRouter();
  const [name, setName] = useState(initial?.display_name ?? "");
  const [primary, setPrimary] = useState(initial?.primary_color ?? "");
  const [accent, setAccent] = useState(initial?.accent_color ?? "");
  const [email, setEmail] = useState(initial?.contact_email ?? "");
  const [phone, setPhone] = useState(initial?.contact_phone ?? "");
  const [address, setAddress] = useState(initial?.address ?? "");
  const [logoId, setLogoId] = useState<string | null>(initial?.logo_file_id ?? null);
  const [logoUrl, setLogoUrl] = useState<string | null>(initial?.logo_url ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const shownPrimary = HEX.test(primary) ? primary : DEFAULT_PRIMARY;
  const shownAccent = HEX.test(accent) ? accent : DEFAULT_ACCENT;
  const badColor = (primary !== "" && !HEX.test(primary)) || (accent !== "" && !HEX.test(accent));

  async function onLogo(file: File | undefined) {
    if (!file) return;
    setError(null);
    setSaved(false);
    if (!["image/png", "image/jpeg"].includes(file.type)) return setError("The logo must be a PNG or JPEG image.");
    if (file.size > 2 * 1024 * 1024) return setError("The logo must be 2 MB or smaller.");
    setBusy(true);
    const res = await uploadFile("branding_logo", file);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    if (res.data.status !== "ready") return setError(res.data.rejection_reason ?? "The logo was not accepted.");
    setLogoId(res.data.id);
    setLogoUrl(URL.createObjectURL(file));
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (badColor) return;
    setBusy(true);
    setError(null);
    setSaved(false);
    const res = await apiCall<Branding>("PUT", "/organization/branding", {
      display_name: blank(name),
      primary_color: blank(primary)?.toUpperCase() ?? null,
      accent_color: blank(accent)?.toUpperCase() ?? null,
      contact_email: blank(email),
      contact_phone: blank(phone),
      address: blank(address),
      logo_file_id: logoId,
    });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setSaved(true);
    router.refresh();
  }

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[1fr_22rem]">
      <form onSubmit={save} className="card card-body space-y-5">
        {!canEdit && (
          <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-600">Only owners and admins can change the branding.</p>
        )}
        <fieldset disabled={!canEdit || busy} className="space-y-5">
          <label className="field-label">
            Company name on documents
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder={orgName} maxLength={120} className="input" />
            <span className="mt-1 block text-xs font-normal text-slate-500">Left empty, documents use “{orgName}”.</span>
          </label>

          <div>
            <p className="field-label">Logo</p>
            <div className="mt-1 flex items-center gap-4">
              <div className="flex h-16 w-32 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
                {logoUrl ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={logoUrl} alt="Current logo" className="max-h-14 max-w-28 object-contain" />
                ) : (
                  <span className="text-xs text-slate-400">No logo</span>
                )}
              </div>
              <label className="btn btn-secondary btn-sm cursor-pointer">
                <Icon name="upload" className="h-4 w-4" />
                {logoId ? "Replace logo" : "Upload logo"}
                <input type="file" accept="image/png,image/jpeg" className="sr-only" aria-label="Logo file" onChange={(e) => onLogo(e.target.files?.[0])} />
              </label>
              {logoId && (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setLogoId(null); setLogoUrl(null); }}>
                  Remove
                </button>
              )}
            </div>
            <p className="mt-1 text-xs text-slate-500">PNG or JPEG, up to 2 MB. A wide logo on a white background prints best.</p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            {([
              ["Main colour", primary, setPrimary, DEFAULT_PRIMARY],
              ["Accent colour", accent, setAccent, DEFAULT_ACCENT],
            ] as const).map(([label, value, set, fallback]) => (
              <label key={label} className="field-label">
                {label}
                <span className="flex items-center gap-2">
                  <input
                    type="color"
                    aria-label={`${label} picker`}
                    value={HEX.test(value) ? value : fallback}
                    onChange={(e) => set(e.target.value.toUpperCase())}
                    className="h-10 w-12 cursor-pointer rounded border border-slate-200"
                  />
                  <input value={value} onChange={(e) => set(e.target.value.trim())} placeholder={fallback} aria-invalid={value !== "" && !HEX.test(value)} className="input font-mono" />
                </span>
              </label>
            ))}
          </div>
          {badColor && <p className="text-sm text-red-700">Write colours as # and six hex digits, for example #0F766E.</p>}

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="field-label">
              Contact email
              <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} className="input" />
            </label>
            <label className="field-label">
              Contact phone
              <input value={phone} onChange={(e) => setPhone(e.target.value)} className="input" />
            </label>
          </div>
          <label className="field-label">
            Address
            <textarea value={address} onChange={(e) => setAddress(e.target.value)} rows={3} className="input" />
          </label>
        </fieldset>

        {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</p>}
        {saved && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">Branding saved. New documents will use it.</p>}
        {canEdit && (
          <button type="submit" disabled={busy || badColor} className="btn btn-primary">
            {busy ? "Saving…" : "Save branding"}
          </button>
        )}
      </form>

      <aside className="card overflow-hidden">
        <p className="px-5 pt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">Preview</p>
        <div className="m-5 overflow-hidden rounded-lg border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between gap-3 px-4 py-3 text-white" style={{ background: shownPrimary }}>
            <span className="font-semibold">{name.trim() || orgName}</span>
            {logoUrl && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={logoUrl} alt="" className="h-8 rounded bg-white p-0.5" />
            )}
          </div>
          <div className="h-1" style={{ background: shownAccent }} />
          <div className="space-y-2 bg-white p-4 text-xs text-slate-600">
            <p className="text-sm font-semibold text-slate-900">Solar proposal</p>
            <div className="h-2 w-3/4 rounded bg-slate-100" />
            <div className="h-2 w-1/2 rounded bg-slate-100" />
            <div className="h-2 w-2/3 rounded bg-slate-100" />
            <p className="pt-2 text-slate-500">{[email, phone].filter((x) => x.trim()).join(" · ") || "Contact details"}</p>
          </div>
        </div>
      </aside>
    </div>
  );
}

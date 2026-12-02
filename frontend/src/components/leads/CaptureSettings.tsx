"use client";

import { useState } from "react";

import Icon from "@/components/ui/Icon";
import { apiPost, apiPut, describeError } from "@/lib/client";
import type { Capture } from "@/lib/leads";

type Member = { user_id: string; full_name: string };

/** The public enquiry form: switch it on, write the welcome line, choose who gets new enquiries,
 *  and copy the link for the website, WhatsApp, Instagram or a QR code on a flyer. */
export default function CaptureSettings({ initial, members, origin, canManage }: { initial: Capture; members: Member[]; origin: string; canManage: boolean }) {
  const [cap, setCap] = useState(initial);
  const [enabled, setEnabled] = useState(initial.enabled);
  const [intro, setIntro] = useState(initial.intro ?? "");
  const [assign, setAssign] = useState(initial.assign_to?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const url = cap.path ? `${origin}${cap.path}` : "";

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const res = await apiPut<Capture>("/leads/capture", { enabled, intro: intro.trim() || null, assign_to: assign || null });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setCap(res.data);
    setError(null);
    setNotice(res.data.enabled ? "Saved. The form is live." : "Saved. The form is switched off.");
  }

  async function rotate() {
    if (!window.confirm("Make a new link? The current link, and any QR codes printed with it, stop working at once.")) return;
    setBusy(true);
    const res = await apiPost<Capture>("/leads/capture/rotate");
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setCap(res.data);
    setNotice("New link made. Update it on your website and social pages.");
  }

  async function copy() {
    await navigator.clipboard.writeText(url);
    setNotice("Link copied.");
  }

  const embed = url ? `<a href="${url}" target="_blank" rel="noopener">Get a free solar quote</a>` : "";

  return (
    <div className="space-y-6">
      {error && <p role="alert" className="alert-error">{error}</p>}
      {notice && <p role="status" className="alert-success">{notice}</p>}

      {cap.enabled && url && (
        <section className="card card-body space-y-3">
          <h2 className="section-title">Your form link</h2>
          <div className="flex flex-wrap items-center gap-2">
            <code className="min-w-0 flex-1 break-all rounded-lg bg-slate-50 px-3 py-2 text-sm">{url}</code>
            <button type="button" className="btn btn-secondary" onClick={copy}>
              <Icon name="link" className="h-4 w-4" /> Copy
            </button>
            <a href={cap.path} target="_blank" rel="noopener noreferrer" className="btn btn-secondary">Open</a>
            <a href={`https://wa.me/?text=${encodeURIComponent(`Get a free solar quote: ${url}`)}`} target="_blank" rel="noopener noreferrer" className="btn btn-secondary">
              Share on WhatsApp
            </a>
          </div>
          <p className="text-sm text-slate-600">
            Put it on your website as a button, in your Google Business profile, Instagram bio and WhatsApp Business catalogue, or print it as a QR
            code. Each enquiry becomes a new lead{cap.assign_to ? ` for ${cap.assign_to.name}` : ""}. If the same mobile number already has an open
            lead, the message is added to that lead instead.
          </p>
          <label className="field-label">
            Website button (HTML)
            <textarea readOnly rows={2} value={embed} className="input font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
          </label>
        </section>
      )}

      <form onSubmit={save} className="card card-body space-y-4">
        <h2 className="section-title">Settings</h2>
        <fieldset disabled={!canManage || busy} className="space-y-4">
          <label className="flex items-center gap-2 text-sm font-medium">
            <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Accept enquiries through the form
          </label>
          <label className="field-label">
            Welcome line shown on the form (optional)
            <textarea rows={2} maxLength={1000} value={intro} onChange={(e) => setIntro(e.target.value)} className="input" placeholder="Free site survey in Pune and nearby. We reply within one working day." />
          </label>
          <label className="field-label max-w-sm">
            Give new enquiries to
            <select value={assign} onChange={(e) => setAssign(e.target.value)} className="input">
              <option value="">Nobody (they show as unassigned)</option>
              {members.map((m) => (
                <option key={m.user_id} value={m.user_id}>{m.full_name}</option>
              ))}
            </select>
          </label>
        </fieldset>
        {canManage ? (
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={busy} className="btn btn-primary">Save</button>
            {cap.form_key && (
              <button type="button" disabled={busy} className="btn btn-ghost" onClick={rotate}>Make a new link</button>
            )}
          </div>
        ) : (
          <p className="text-sm text-slate-500">Only owners and admins can change the form.</p>
        )}
      </form>

      <p className="text-xs text-slate-500">
        The form asks for name, mobile, email, city, PIN code, customer type, monthly bill and a message. It is protected against bots, and one
        address can send at most 5 enquiries an hour. The visitor&apos;s IP address is kept for 30 days for that limit only.
      </p>
    </div>
  );
}

"use client";

import { useState } from "react";

type Props = {
  label: string;
  button: string;
  danger?: boolean;
  placeholder?: string;
  onSubmit: (reason: string) => Promise<void>;
  onCancel: () => void;
};

/** Asks for the reason behind a platform action; the reason is kept in the activity log. */
export default function ReasonForm({ label, button, danger = false, placeholder, onSubmit, onCancel }: Props) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    await onSubmit(reason.trim());
    setBusy(false);
  }
  return (
    <form onSubmit={submit} className="mt-3 grid gap-3 rounded-lg bg-slate-50 p-3 sm:grid-cols-[1fr_auto_auto] sm:items-end">
      <label className="field-label">
        {label}
        <input
          required
          autoFocus
          minLength={3}
          maxLength={200}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder={placeholder}
          className="input"
        />
      </label>
      <button type="submit" className={`btn ${danger ? "btn-danger" : "btn-primary"}`} disabled={busy}>
        {button}
      </button>
      <button type="button" className="btn btn-ghost" onClick={onCancel} disabled={busy}>
        Cancel
      </button>
    </form>
  );
}

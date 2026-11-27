"use client";

import { useState } from "react";

import { apiGet, describeError } from "@/lib/client";
import type { StoredFile } from "@/lib/upload";

/** Download links expire after a few minutes, so one is fetched only when clicked. */
export default function DatasheetLink({ fileId }: { fileId: string }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function open() {
    setBusy(true);
    setError(null);
    const res = await apiGet<StoredFile>(`/organization/files/${fileId}`);
    setBusy(false);
    if (!res.ok) return setError(res.error.code === "not_found" ? "Datasheet not available" : describeError(res.error));
    if (!res.data.download_url) return setError("Datasheet not available");
    window.location.assign(res.data.download_url);
  }

  return (
    <>
      <button type="button" onClick={open} disabled={busy} className="text-brand hover:underline disabled:opacity-50">
        {busy ? "Opening…" : "Download datasheet"}
      </button>
      {error && <span role="alert" className="ml-2 text-red-700">{error}</span>}
    </>
  );
}

"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPost, describeError } from "@/lib/client";

export default function NewVersionButton({ productId, hasApproved }: { productId: string; hasApproved: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setBusy(true);
    setError(null);
    const res = await apiPost(`/catalogue/products/${productId}/versions`);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    router.refresh();
  }

  return (
    <div className="text-right">
      <button
        type="button"
        onClick={start}
        disabled={busy}
        className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"
        title={hasApproved ? "Copies the approved specification into a new draft" : undefined}
      >
        {busy ? "Starting…" : "Start a new version"}
      </button>
      {error && <p role="alert" className="mt-1 text-sm text-red-700">{error}</p>}
    </div>
  );
}

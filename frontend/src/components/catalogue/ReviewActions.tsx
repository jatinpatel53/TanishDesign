"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPost, describeError } from "@/lib/client";

type Props = { productId: string; versionId: string; blocked: boolean };

export default function ReviewActions({ productId, versionId, blocked }: Props) {
  const router = useRouter();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(kind: "approve" | "return") {
    if (kind === "return" && !note.trim()) return setError("Say what needs to change before returning it.");
    setBusy(true);
    setError(null);
    const res = await apiPost(`/catalogue/products/${productId}/versions/${versionId}/${kind}`, {
      note: note.trim() || undefined,
    });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    setNote("");
    router.refresh();
  }

  if (blocked) {
    return (
      <p className="mt-4 rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-600">
        You created, edited or sent this version for review, so someone else has to approve it.
      </p>
    );
  }

  return (
    <div className="mt-5 border-t border-slate-200 pt-4">
      <h3 className="font-medium">Your review</h3>
      <p className="text-sm text-slate-500">Check each value against the datasheet before approving. Approved data is used in designs.</p>
      <label className="mt-3 block text-sm">
        <span className="text-slate-700">Note (required when returning)</span>
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          maxLength={2000}
          rows={3}
          className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5"
        />
      </label>
      {error && <p role="alert" className="mt-2 text-sm text-red-700">{error}</p>}
      <div className="mt-3 flex gap-3">
        <button
          type="button"
          onClick={() => act("approve")}
          disabled={busy}
          className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
        >
          Approve
        </button>
        <button
          type="button"
          onClick={() => act("return")}
          disabled={busy}
          className="rounded-md border border-slate-300 px-4 py-2 text-sm hover:bg-slate-50 disabled:opacity-50"
        >
          Return for changes
        </button>
      </div>
    </div>
  );
}

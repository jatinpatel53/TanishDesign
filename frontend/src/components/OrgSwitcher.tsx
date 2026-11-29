"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPost, describeError } from "@/lib/client";

type Org = { organization_id: string; organization_name: string };

export default function OrgSwitcher({ orgs, active }: { orgs: Org[]; active: string | null }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (orgs.length < 2) return null;
  return (
    <label className="text-sm text-slate-600">
      <span className="sr-only">Organization</span>
      <select
        className="max-w-[12rem] rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm shadow-sm"
        value={active ?? ""}
        disabled={busy}
        onChange={async (e) => {
          setBusy(true);
          setError(null);
          const res = await apiPost("/auth/active-organization", { organization_id: e.target.value });
          setBusy(false);
          if (!res.ok) setError(describeError(res.error));
          // Pages show the active organization's data, so re-render them for the new one.
          router.refresh();
        }}
      >
        {orgs.map((o) => (
          <option key={o.organization_id} value={o.organization_id}>
            {o.organization_name}
          </option>
        ))}
      </select>
      {error && <span role="alert" className="ml-2 text-red-700">{error}</span>}
    </label>
  );
}

"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPost } from "@/lib/client";

type Org = { organization_id: string; organization_name: string };

export default function OrgSwitcher({ orgs, active }: { orgs: Org[]; active: string | null }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  if (orgs.length < 2) return null;
  return (
    <label className="text-sm text-slate-600">
      <span className="sr-only">Organization</span>
      <select
        className="rounded-md border border-slate-300 px-2 py-1"
        value={active ?? ""}
        disabled={busy}
        onChange={async (e) => {
          setBusy(true);
          await apiPost("/auth/active-organization", { organization_id: e.target.value });
          setBusy(false);
          router.refresh();
        }}
      >
        {orgs.map((o) => (
          <option key={o.organization_id} value={o.organization_id}>
            {o.organization_name}
          </option>
        ))}
      </select>
    </label>
  );
}

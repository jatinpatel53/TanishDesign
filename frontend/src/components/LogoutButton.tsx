"use client";

import { useRouter } from "next/navigation";

import { apiPost } from "@/lib/client";

export default function LogoutButton() {
  const router = useRouter();
  return (
    <button
      type="button"
      onClick={async () => {
        await apiPost("/auth/logout");
        router.push("/login");
        router.refresh();
      }}
      className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50"
    >
      Sign out
    </button>
  );
}

"use client";

import { useRouter } from "next/navigation";

import Icon from "@/components/ui/Icon";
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
      className="btn btn-ghost"
      title="Sign out"
    >
      <Icon name="logout" className="h-[18px] w-[18px]" />
      <span className="hidden md:inline">Sign out</span>
    </button>
  );
}

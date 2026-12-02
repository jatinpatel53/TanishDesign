import { redirect } from "next/navigation";

import { getMe } from "@/lib/api";

export const dynamic = "force-dynamic";

/** Short address for the platform owner. Everyone else ends up at a 404 on the console. */
export default async function AdminShortcut() {
  if (!(await getMe())) redirect("/login?next=/app/platform");
  redirect("/app/platform");
}

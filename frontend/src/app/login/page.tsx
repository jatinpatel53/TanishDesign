import { redirect } from "next/navigation";

import AuthForm from "@/components/AuthForm";
import { getMe } from "@/lib/api";

export const dynamic = "force-dynamic";

type Props = { searchParams: Promise<{ next?: string }> };

export default async function LoginPage({ searchParams }: Props) {
  if (await getMe()) {
    // Already signed in: go where the user was heading (same-site paths only).
    const { next } = await searchParams;
    redirect(next && next.startsWith("/") && !next.startsWith("//") ? next : "/app");
  }
  return <AuthForm mode="login" />;
}

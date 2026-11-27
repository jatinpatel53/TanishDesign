import { redirect } from "next/navigation";

import AuthForm from "@/components/AuthForm";
import { getMe } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function RegisterPage() {
  if (await getMe()) redirect("/app");
  return <AuthForm mode="register" />;
}

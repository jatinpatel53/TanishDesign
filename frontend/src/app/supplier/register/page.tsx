import { redirect } from "next/navigation";

import SupplierSignupForm from "@/components/market/SupplierSignupForm";
import { getMe } from "@/lib/api";

export const dynamic = "force-dynamic";
export const metadata = { title: "Register as a supplier" };

export default async function SupplierRegisterPage() {
  if (await getMe()) redirect("/app");
  return <SupplierSignupForm />;
}

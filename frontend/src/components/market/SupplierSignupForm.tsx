"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import AuthLayout from "@/components/ui/AuthLayout";
import { apiPost, describeError } from "@/lib/client";

/** Self-service sign-up for marketplace suppliers. The account waits for Tanish Solar Design's
 *  approval before it can list products or answer quote requests. */
export default function SupplierSignupForm() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const f = Object.fromEntries(new FormData(e.currentTarget).entries()) as Record<string, string>;
    const res = await apiPost("/market/supplier/register", { ...f, about: f.about?.trim() || null });
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    router.push("/app/supplier");
    router.refresh();
  }

  return (
    <AuthLayout
      title="Sell on Tanish Solar Design"
      subtitle="Register your company as a supplier. Solar installers and EPC companies on the platform can then buy from you and ask you for quotes. There is no fee for suppliers."
    >
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="field-label">
            Your name
            <input name="full_name" required autoComplete="name" className="input" />
          </label>
          <label className="field-label">
            Business name (shown to buyers)
            <input name="organization_name" required autoComplete="organization" className="input" />
          </label>
        </div>
        <label className="field-label">
          Legal name (as on your GST registration)
          <input name="legal_name" required className="input" />
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="field-label">
            GSTIN
            <input name="gstin" required minLength={15} maxLength={15} className="input font-mono uppercase" placeholder="24ABCDE1234F1Z5" />
          </label>
          <label className="field-label">
            Business phone
            <input name="contact_phone" required type="tel" autoComplete="tel" className="input" />
          </label>
        </div>
        <label className="field-label">
          Business address
          <textarea name="address" required rows={2} className="input" />
        </label>
        <label className="field-label">
          What you sell (optional)
          <textarea name="about" rows={2} maxLength={2000} className="input" placeholder="Modules, inverters, structures… brands and regions you serve" />
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="field-label">
            Email (your login)
            <input name="email" type="email" required autoComplete="email" className="input" />
          </label>
          <label className="field-label">
            Password
            <input name="password" type="password" required minLength={12} autoComplete="new-password" className="input" />
            <span className="hint block">At least 12 characters.</span>
          </label>
        </div>
        {error && (
          <p role="alert" className="alert-error">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy} className="btn btn-primary w-full py-2.5">
          {busy ? "Please wait…" : "Register as a supplier"}
        </button>
        <p className="text-xs text-slate-500">
          Tanish Solar Design checks your details before you can sell. Your prices are private: other suppliers never see
          them.
        </p>
      </form>
      <p className="mt-6 text-center text-sm text-slate-600">
        Already registered? <Link className="link" href="/login">Sign in</Link> · Buying for a solar company?{" "}
        <Link className="link" href="/register">Create a company account</Link>
      </p>
    </AuthLayout>
  );
}

"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import AuthLayout from "@/components/ui/AuthLayout";
import { apiPost, describeError, safeNext } from "@/lib/client";

type Mode = "login" | "register";

const input = "input";

export default function AuthForm({ mode }: { mode: Mode }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = Object.fromEntries(new FormData(e.currentTarget).entries());
    const res = await apiPost(`/auth/${mode}`, body);
    setBusy(false);
    if (!res.ok) {
      setError(describeError(res.error));
      return;
    }
    router.push(safeNext());
    router.refresh();
  }

  const isRegister = mode === "register";
  return (
    <AuthLayout
      title={isRegister ? "Create your account" : "Sign in"}
      subtitle={isRegister ? "Set up your company workspace in under a minute." : "Welcome back. Sign in to your workspace."}
    >
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        {isRegister && (
          <>
            <label className="field-label">
              Your name
              <input name="full_name" required autoComplete="name" className={input} />
            </label>
            <label className="field-label">
              Company name
              <input name="organization_name" required autoComplete="organization" className={input} />
            </label>
          </>
        )}
        <label className="field-label">
          Email
          <input name="email" type="email" required autoComplete="email" className={input} />
        </label>
        <label className="field-label">
          Password
          <input
            name="password"
            type="password"
            required
            minLength={isRegister ? 12 : undefined}
            autoComplete={isRegister ? "new-password" : "current-password"}
            className={input}
          />
          {isRegister && <span className="hint block">At least 12 characters.</span>}
        </label>
        {error && (
          <p role="alert" className="alert-error">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="btn btn-primary w-full py-2.5"
        >
          {busy ? "Please wait…" : isRegister ? "Create account" : "Sign in"}
        </button>
      </form>
      <p className="mt-6 text-center text-sm text-slate-600">
        {isRegister ? (
          <>
            Already have an account? <Link className="link" href="/login">Sign in</Link>
          </>
        ) : (
          <>
            New here? <Link className="link" href="/register">Create an account</Link>
          </>
        )}
      </p>
      <p className="mt-2 text-center text-sm text-slate-600">
        Are you a supplier? <Link className="link" href="/supplier/register">Sell on the marketplace</Link>
      </p>
    </AuthLayout>
  );
}

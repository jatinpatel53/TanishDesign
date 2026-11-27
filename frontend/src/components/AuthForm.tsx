"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPost, describeError, safeNext } from "@/lib/client";

type Mode = "login" | "register";

const input =
  "mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/30";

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
    <main className="mx-auto max-w-sm px-6 py-16">
      <h1 className="text-2xl font-semibold text-brand">{isRegister ? "Create your account" : "Sign in"}</h1>
      <form onSubmit={onSubmit} className="mt-8 space-y-4" noValidate>
        {isRegister && (
          <>
            <label className="block text-sm font-medium">
              Your name
              <input name="full_name" required autoComplete="name" className={input} />
            </label>
            <label className="block text-sm font-medium">
              Company name
              <input name="organization_name" required autoComplete="organization" className={input} />
            </label>
          </>
        )}
        <label className="block text-sm font-medium">
          Email
          <input name="email" type="email" required autoComplete="email" className={input} />
        </label>
        <label className="block text-sm font-medium">
          Password
          <input
            name="password"
            type="password"
            required
            minLength={isRegister ? 12 : undefined}
            autoComplete={isRegister ? "new-password" : "current-password"}
            className={input}
          />
          {isRegister && <span className="mt-1 block text-xs text-slate-500">At least 12 characters.</span>}
        </label>
        {error && (
          <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-md bg-brand px-4 py-2 font-medium text-white hover:opacity-90 disabled:opacity-60"
        >
          {busy ? "Please wait…" : isRegister ? "Create account" : "Sign in"}
        </button>
      </form>
      <p className="mt-6 text-sm text-slate-600">
        {isRegister ? (
          <>
            Already have an account? <Link className="text-brand underline" href="/login">Sign in</Link>
          </>
        ) : (
          <>
            New here? <Link className="text-brand underline" href="/register">Create an account</Link>
          </>
        )}
      </p>
    </main>
  );
}

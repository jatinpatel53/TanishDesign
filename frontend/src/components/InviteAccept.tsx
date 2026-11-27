"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { apiGet, apiPost, describeError } from "@/lib/client";
import { ROLE_LABEL } from "@/lib/roles";

type Preview = { organization_name: string; email: string; role: string; status: string; account_exists: boolean };
type MeLite = { user: { email: string } };

const STORE = "tsdc_invite_token";
const input =
  "mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/30";

export default function InviteAccept() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [me, setMe] = useState<MeLite | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    async function load() {
      // The token is in the URL fragment, which browsers never send to a server.
      const fromHash = window.location.hash.slice(1);
      const t = fromHash || sessionStorage.getItem(STORE);
      if (!t) {
        setError("This invitation link is incomplete.");
        return;
      }
      sessionStorage.setItem(STORE, t);
      if (fromHash) history.replaceState(null, "", "/invite");
      setToken(t);
      const [p, m] = await Promise.all([
        apiPost<Preview>("/invitations/preview", { token: t }),
        apiGet<MeLite>("/auth/me"),
      ]);
      if (p.ok) setPreview(p.data);
      else setError(describeError(p.error));
      if (m.ok) setMe(m.data);
    }
    void load();
  }, []);

  async function accept(extra: Record<string, FormDataEntryValue> = {}) {
    if (!token) return;
    setBusy(true);
    setError(null);
    const res = await apiPost("/invitations/accept", { token, ...extra });
    setBusy(false);
    if (!res.ok) {
      setError(describeError(res.error));
      return;
    }
    sessionStorage.removeItem(STORE);
    router.push("/app");
    router.refresh();
  }

  const sameEmail = me && preview && me.user.email.toLowerCase() === preview.email.toLowerCase();

  return (
    <main className="mx-auto max-w-md px-6 py-16">
      <h1 className="text-2xl font-semibold text-brand">Join an organization</h1>
      {error && <p role="alert" className="mt-6 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {!preview && !error && <p className="mt-6 text-slate-600">Checking your invitation…</p>}

      {preview && (
        <div className="mt-6 space-y-4">
          <p>
            You are invited to <strong>{preview.organization_name}</strong> as{" "}
            <strong>{ROLE_LABEL[preview.role] ?? preview.role}</strong>, using <strong>{preview.email}</strong>.
          </p>

          {preview.status !== "pending" ? (
            <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">
              This invitation is {preview.status}. Ask the person who invited you for a new link.
            </p>
          ) : sameEmail ? (
            <button type="button" disabled={busy} onClick={() => accept()} className="rounded-md bg-brand px-4 py-2 font-medium text-white disabled:opacity-60">
              Accept invitation
            </button>
          ) : me ? (
            <div className="space-y-3 text-sm text-slate-700">
              <p>
                You are signed in as {me.user.email}. This invitation is for {preview.email}. Sign out, then sign in
                or create an account with that email to accept.
              </p>
              <button
                type="button"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  await apiPost("/auth/logout");
                  setMe(null);
                  setBusy(false);
                  router.refresh();
                }}
                className="rounded-md border border-slate-300 px-3 py-1.5 hover:bg-slate-50 disabled:opacity-60"
              >
                Sign out of {me.user.email}
              </button>
            </div>
          ) : preview.account_exists ? (
            <p className="text-sm text-slate-700">
              You already have an account.{" "}
              <Link className="text-brand underline" href="/login?next=/invite">Sign in</Link> to accept.
            </p>
          ) : (
            <form
              className="space-y-4"
              onSubmit={(e) => {
                e.preventDefault();
                accept(Object.fromEntries(new FormData(e.currentTarget).entries()));
              }}
            >
              <label className="block text-sm font-medium">
                Your name
                <input name="full_name" required autoComplete="name" className={input} />
              </label>
              <label className="block text-sm font-medium">
                Choose a password
                <input name="password" type="password" required minLength={12} autoComplete="new-password" className={input} />
                <span className="mt-1 block text-xs text-slate-500">At least 12 characters.</span>
              </label>
              <button type="submit" disabled={busy} className="w-full rounded-md bg-brand px-4 py-2 font-medium text-white disabled:opacity-60">
                Create account and join
              </button>
            </form>
          )}
        </div>
      )}
    </main>
  );
}

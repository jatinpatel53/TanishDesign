"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import AuthLayout from "@/components/ui/AuthLayout";
import { apiGet, apiPost, describeError } from "@/lib/client";
import { ROLE_LABEL } from "@/lib/roles";

type Preview = { organization_name: string; email: string; role: string; status: string; account_exists: boolean };
type MeLite = { user: { email: string } };

const STORE = "tsdc_invite_token";
const input = "input";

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
    <AuthLayout title="Join your team" subtitle="Accept your invitation to start working together.">
      {error && <p role="alert" className="alert-error">{error}</p>}
      {!preview && !error && <p className="text-slate-600">Checking your invitation…</p>}

      {preview && (
        <div className="space-y-4">
          <p>
            You are invited to <strong>{preview.organization_name}</strong> as{" "}
            <strong>{ROLE_LABEL[preview.role] ?? preview.role}</strong>, using <strong>{preview.email}</strong>.
          </p>

          {preview.status !== "pending" ? (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">
              This invitation is {preview.status}. Ask the person who invited you for a new link.
            </p>
          ) : sameEmail ? (
            <button type="button" disabled={busy} onClick={() => accept()} className="btn btn-primary">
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
                className="btn btn-secondary"
              >
                Sign out of {me.user.email}
              </button>
            </div>
          ) : preview.account_exists ? (
            <p className="text-sm text-slate-700">
              You already have an account.{" "}
              <Link className="link" href="/login?next=/invite">Sign in</Link> to accept.
            </p>
          ) : (
            <form
              className="space-y-4"
              onSubmit={(e) => {
                e.preventDefault();
                accept(Object.fromEntries(new FormData(e.currentTarget).entries()));
              }}
            >
              <label className="field-label">
                Your name
                <input name="full_name" required autoComplete="name" className={input} />
              </label>
              <label className="field-label">
                Choose a password
                <input name="password" type="password" required minLength={12} autoComplete="new-password" className={input} />
                <span className="hint block">At least 12 characters.</span>
              </label>
              <button type="submit" disabled={busy} className="btn btn-primary w-full">
                Create account and join
              </button>
            </form>
          )}
        </div>
      )}
    </AuthLayout>
  );
}

import Link from "next/link";

import { getReadiness } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function Home() {
  const ready = await getReadiness();
  const ok = ready?.status === "ready";

  return (
    <main className="mx-auto max-w-2xl px-6 py-16">
      <h1 className="text-3xl font-semibold text-brand">Tanish Solar Design Cloud</h1>
      <p className="mt-2 text-slate-600">
        Solar design, engineering checks, BOM and proposals.
      </p>
      <div className="mt-6 flex gap-3">
        <Link href="/login" className="rounded-md bg-brand px-4 py-2 font-medium text-white hover:opacity-90">
          Sign in
        </Link>
        <Link href="/register" className="rounded-md border border-slate-300 px-4 py-2 hover:bg-slate-50">
          Create account
        </Link>
      </div>

      <section className="mt-10 rounded-lg border border-slate-200 p-5" aria-live="polite">
        <h2 className="text-sm font-medium uppercase tracking-wide text-slate-500">System status</h2>
        <p className="mt-2 flex items-center gap-2">
          <span
            className={`inline-block h-2.5 w-2.5 rounded-full ${ok ? "bg-emerald-500" : "bg-red-500"}`}
            aria-hidden
          />
          {ready === null ? "API unreachable" : ok ? "API and database ready" : "API not ready"}
        </p>
        {ready && (
          <dl className="mt-3 grid grid-cols-2 gap-1 text-sm text-slate-600">
            {Object.entries(ready.checks).map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="capitalize">{k}</dt>
                <dd className="font-mono">{v}</dd>
              </div>
            ))}
          </dl>
        )}
      </section>
    </main>
  );
}

import { redirect } from "next/navigation";

import AppHeader from "@/components/AppHeader";
import { getMe } from "@/lib/api";
import { ROLE_LABEL } from "@/lib/roles";

export const dynamic = "force-dynamic";

export default async function Dashboard() {
  const me = await getMe();
  if (!me) redirect("/login");

  return (
    <main className="mx-auto max-w-3xl px-6 py-10">
      <AppHeader me={me} />
      <h1 className="mt-8 text-2xl font-semibold">Welcome, {me.user.full_name}</h1>
      <section className="mt-6">
        <h2 className="text-sm font-medium uppercase tracking-wide text-slate-500">Your organizations</h2>
        {me.memberships.length === 0 ? (
          <p className="mt-3 text-slate-600">You are not a member of any organization. Ask an admin for an invitation.</p>
        ) : (
          <ul className="mt-3 divide-y divide-slate-200 rounded-lg border border-slate-200">
            {me.memberships.map((m) => (
              <li key={m.organization_id} className="flex items-center justify-between px-4 py-3">
                <span>
                  {m.organization_name}
                  {m.organization_id === me.active_organization_id && (
                    <span className="ml-2 rounded bg-brand/10 px-1.5 py-0.5 text-xs text-brand">active</span>
                  )}
                </span>
                <span className="text-sm text-slate-600">{ROLE_LABEL[m.role] ?? m.role}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-6 text-sm text-slate-500">Projects, catalogue and design studio arrive in later phases.</p>
      </section>
    </main>
  );
}

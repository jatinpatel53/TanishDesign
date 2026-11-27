import { redirect } from "next/navigation";

import LogoutButton from "@/components/LogoutButton";
import { getMe } from "@/lib/api";

export const dynamic = "force-dynamic";

const ROLE_LABEL: Record<string, string> = {
  owner: "Owner",
  admin: "Admin",
  engineer: "Designer / Engineer",
  sales: "Sales",
  procurement: "Procurement",
  warehouse: "Warehouse",
  catalogue_editor: "Catalogue editor",
  catalogue_approver: "Catalogue approver",
  viewer: "Viewer",
};

export default async function Dashboard() {
  const me = await getMe();
  if (!me) redirect("/login");
  const active = me.memberships.find((m) => m.organization_id === me.active_organization_id);

  return (
    <main className="mx-auto max-w-3xl px-6 py-10">
      <header className="flex items-center justify-between border-b border-slate-200 pb-4">
        <div>
          <p className="text-sm text-slate-500">{active?.organization_name ?? "No organization"}</p>
          <h1 className="text-2xl font-semibold">Welcome, {me.user.full_name}</h1>
        </div>
        <LogoutButton />
      </header>

      <section className="mt-8">
        <h2 className="text-sm font-medium uppercase tracking-wide text-slate-500">Your organizations</h2>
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
        <p className="mt-6 text-sm text-slate-500">
          Projects, catalogue and design studio arrive in later phases.
        </p>
      </section>
    </main>
  );
}

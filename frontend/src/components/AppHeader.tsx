import Link from "next/link";

import LogoutButton from "@/components/LogoutButton";
import OrgSwitcher from "@/components/OrgSwitcher";
import type { Me } from "@/lib/api";
import { CATALOGUE_APPROVER_ROLES, MANAGER_ROLES } from "@/lib/roles";

export default function AppHeader({ me }: { me: Me }) {
  const active = me.memberships.find((m) => m.organization_id === me.active_organization_id);
  return (
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
      <div>
        <p className="text-sm text-slate-500">{active?.organization_name ?? "No organization"}</p>
        <nav className="mt-1 flex gap-4 text-sm">
          <Link href="/app" className="text-brand hover:underline">Dashboard</Link>
          {active && <Link href="/app/catalogue" className="text-brand hover:underline">Catalogue</Link>}
          {active && CATALOGUE_APPROVER_ROLES.has(active.role) && (
            <Link href="/app/catalogue/review" className="text-brand hover:underline">Review queue</Link>
          )}
          {active && <Link href="/app/suppliers" className="text-brand hover:underline">Suppliers</Link>}
          <Link href="/app/members" className="text-brand hover:underline">Members</Link>
          {active && MANAGER_ROLES.has(active.role) && (
            <Link href="/app/audit" className="text-brand hover:underline">Activity log</Link>
          )}
        </nav>
      </div>
      <div className="flex items-center gap-3">
        <OrgSwitcher orgs={me.memberships} active={me.active_organization_id} />
        <span className="text-sm text-slate-600">{me.user.full_name}</span>
        <LogoutButton />
      </div>
    </header>
  );
}

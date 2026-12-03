"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import LogoutButton from "@/components/LogoutButton";
import OrgSwitcher from "@/components/OrgSwitcher";
import Icon, { type IconName } from "@/components/ui/Icon";
import type { Me } from "@/lib/api";
import { CATALOGUE_APPROVER_ROLES, CATALOGUE_EDITOR_ROLES, MANAGER_ROLES, ROLE_LABEL } from "@/lib/roles";

type Item = { href: string; label: string; icon: IconName; exact?: boolean };
type Group = { title?: string; items: Item[] };

function navFor(role: string | null, kind: string | null, platformAdmin: boolean, tsdStock: boolean): Group[] {
  const platform: Group[] = platformAdmin
    ? [{ title: "Platform", items: [{ href: "/app/platform", label: "Control center", icon: "shield" }] }]
    : [];
  if (!role) return [{ items: [{ href: "/app", label: "Dashboard", icon: "dashboard", exact: true }] }, ...platform];
  if (kind === "supplier") {
    // A marketplace seller only sells: its own listings, quote requests and orders.
    return [
      { items: [{ href: "/app/supplier", label: "Dashboard", icon: "dashboard", exact: true }] },
      {
        title: "Selling",
        items: [
          { href: "/app/supplier/listings", label: "My products & prices", icon: "tag" },
          { href: "/app/supplier/rfqs", label: "Quote requests", icon: "file" },
          { href: "/app/supplier/orders", label: "Orders", icon: "truck" },
        ],
      },
      { title: "Organization", items: [{ href: "/app/members", label: "Team", icon: "users" }] },
      ...platform,
    ];
  }
  const catalogue: Item[] = [{ href: "/app/catalogue", label: "Products", icon: "box", exact: true }];
  if (CATALOGUE_EDITOR_ROLES.has(role)) catalogue.push({ href: "/app/catalogue/import", label: "Import", icon: "upload" });
  if (CATALOGUE_APPROVER_ROLES.has(role)) catalogue.push({ href: "/app/catalogue/review", label: "Review queue", icon: "check" });
  catalogue.push({ href: "/app/suppliers", label: "Suppliers", icon: "truck" });
  const sales: Item[] = [
    { href: "/app/leads", label: "Leads", icon: "funnel" },
    { href: "/app/projects", label: "Projects", icon: "sun" },
    { href: "/app/customers", label: "Customers", icon: "building" },
    { href: "/app/sites", label: "Sites", icon: "map" },
  ];
  const org: Item[] = [
    { href: "/app/members", label: "Team", icon: "users" },
    { href: "/app/billing", label: "Plan & billing", icon: "card" },
  ];
  if (MANAGER_ROLES.has(role)) org.push({ href: "/app/accounting", label: "Accounting", icon: "book" });
  if (MANAGER_ROLES.has(role)) org.push({ href: "/app/branding", label: "Branding", icon: "file" });
  if (MANAGER_ROLES.has(role)) org.push({ href: "/app/audit", label: "Activity log", icon: "activity" });
  return [
    { items: [{ href: "/app", label: "Dashboard", icon: "dashboard", exact: true }] },
    { title: "Sales", items: sales },
    { title: "Catalogue", items: catalogue },
    {
      title: "Stock",
      items: [
        { href: "/app/inventory", label: "Inventory", icon: "archive" },
        { href: "/app/purchasing", label: "Purchasing", icon: "cart" },
        ...(tsdStock ? [{ href: "/app/tsd-stock", label: "TSD stock", icon: "box" as IconName }] : []),
      ],
    },
    {
      title: "Marketplace",
      items: [
        { href: "/app/market", label: "Buy from suppliers", icon: "cart", exact: true },
        { href: "/app/market/rfqs", label: "Quote requests", icon: "file" },
        { href: "/app/market/orders", label: "Marketplace orders", icon: "truck" },
      ],
    },
    { title: "Organization", items: org },
    ...platform,
  ];
}

function isActive(path: string, item: Item, all: Item[]): boolean {
  if (item.exact) {
    // "Products" stays active on product pages but not on sibling sections like Import.
    if (path === item.href) return true;
    const deeper = all.some((o) => o !== item && o.href.startsWith(item.href + "/") && path.startsWith(o.href));
    return item.href !== "/app" && path.startsWith(item.href + "/") && !deeper;
  }
  return path === item.href || path.startsWith(item.href + "/");
}

type Support = { email: string | null; phone: string | null };
type ShellProps = { me: Me; platformAdmin?: boolean; tsdStock?: boolean; support?: Support; children: React.ReactNode };

/** Contact details for Tanish Solar Design support, set with SUPPORT_EMAIL and SUPPORT_PHONE. */
function HelpMenu({ support }: { support: Support }) {
  if (!support.email && !support.phone) return null;
  const digits = support.phone?.replace(/[^\d]/g, "") ?? "";
  return (
    <details className="relative">
      <summary className="btn btn-ghost cursor-pointer list-none" aria-label="Help and support">
        <Icon name="phone" className="h-4 w-4" />
        <span className="hidden sm:inline">Help</span>
      </summary>
      <div className="absolute right-0 z-30 mt-2 w-64 rounded-xl border border-slate-200 bg-white p-3 text-sm shadow-lg">
        <p className="font-semibold text-slate-900">Tanish Solar Design support</p>
        <p className="mb-2 text-xs text-slate-500">We usually reply within working hours.</p>
        <ul className="space-y-1">
          {support.email && (
            <li>
              <a className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-slate-700 hover:bg-slate-100" href={`mailto:${support.email}`}>
                <Icon name="mail" className="h-4 w-4" /> {support.email}
              </a>
            </li>
          )}
          {support.phone && (
            <>
              <li>
                <a className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-slate-700 hover:bg-slate-100" href={`tel:+${digits}`}>
                  <Icon name="phone" className="h-4 w-4" /> {support.phone}
                </a>
              </li>
              <li>
                <a
                  className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-slate-700 hover:bg-slate-100"
                  href={`https://wa.me/${digits}`}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <Icon name="mail" className="h-4 w-4" /> WhatsApp
                </a>
              </li>
            </>
          )}
        </ul>
      </div>
    </details>
  );
}

export default function AppShell({ me, platformAdmin = false, tsdStock = false, support = { email: null, phone: null }, children }: ShellProps) {
  const path = usePathname();
  // The drawer belongs to the page it was opened on, so navigating closes it.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === path;
  const setOpen = (v: boolean) => setOpenOn(v ? path : null);
  const active = me.memberships.find((m) => m.organization_id === me.active_organization_id) ?? null;
  const groups = navFor(active?.role ?? null, active?.organization_kind ?? null, platformAdmin, tsdStock);
  const all = groups.flatMap((g) => g.items);
  const initials = me.user.full_name
    .split(/\s+/)
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  const nav = (
    <nav aria-label="Main" className="flex-1 space-y-6 overflow-y-auto px-3 py-4">
      {groups.map((g, i) => (
        <div key={g.title ?? i}>
          {g.title && <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">{g.title}</p>}
          <ul className="space-y-0.5">
            {g.items.map((item) => {
              const on = isActive(path, item, all);
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    aria-current={on ? "page" : undefined}
                    className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                      on ? "bg-brand-soft text-brand-dark" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                    }`}
                  >
                    <Icon name={item.icon} className="h-[18px] w-[18px]" />
                    {item.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );

  const brand = (
    <Link href="/app" className="flex items-center gap-2.5 px-6 py-5">
      <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-gradient-to-br from-sun to-amber-500 text-white shadow-sm">
        <Icon name="sun" className="h-5 w-5" />
      </span>
      <span className="leading-tight">
        <span className="block text-sm font-semibold text-slate-900">Tanish Solar</span>
        <span className="block text-xs text-slate-500">Design Cloud</span>
      </span>
    </Link>
  );

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col border-r border-slate-200 bg-white lg:flex">
        {brand}
        {nav}
        <div className="border-t border-slate-200 p-4 text-xs text-slate-400">© Tanish Solar Design Cloud</div>
      </aside>

      {/* Mobile drawer */}
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button type="button" aria-label="Close menu" className="absolute inset-0 bg-slate-900/40" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 flex w-72 flex-col bg-white shadow-xl">
            <div className="flex items-center justify-between pr-3">
              {brand}
              <button type="button" onClick={() => setOpen(false)} className="btn btn-ghost" aria-label="Close menu">
                <Icon name="close" />
              </button>
            </div>
            {nav}
          </aside>
        </div>
      )}

      <div className="lg:pl-64">
        <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-slate-200 bg-white/90 px-4 backdrop-blur sm:px-6">
          <button type="button" onClick={() => setOpen(true)} className="btn btn-ghost -ml-2 lg:hidden" aria-label="Open menu">
            <Icon name="menu" />
          </button>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-slate-900">{active?.organization_name ?? "No organization"}</p>
            {active && (
              <p className="truncate text-xs text-slate-500">
                {active.organization_kind === "supplier" ? "Supplier · " : ""}
                {ROLE_LABEL[active.role] ?? active.role}
              </p>
            )}
          </div>
          <OrgSwitcher orgs={me.memberships} active={me.active_organization_id} />
          <HelpMenu support={support} />
          <div className="hidden items-center gap-2 sm:flex">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-slate-800 text-xs font-semibold text-white" aria-hidden>
              {initials}
            </span>
            <span className="text-sm text-slate-700">{me.user.full_name}</span>
          </div>
          <LogoutButton />
        </header>
        <main className={`mx-auto px-4 sm:px-6 lg:px-8 ${path.endsWith("/design") ? "max-w-[1600px] py-4" : "max-w-6xl py-6 lg:py-8"}`}>{children}</main>
      </div>
    </div>
  );
}

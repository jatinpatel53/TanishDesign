"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const TABS: [string, string][] = [
  ["/app/accounting", "Overview"],
  ["/app/accounting/invoices", "Invoices"],
  ["/app/accounting/money", "Receipts & payments"],
  ["/app/accounting/purchases", "Bills & expenses"],
  ["/app/accounting/reports", "Reports"],
  ["/app/accounting/gst", "GST returns"],
  ["/app/accounting/bank", "Bank reconciliation"],
  ["/app/accounting/tds", "TDS"],
  ["/app/accounting/assets", "Fixed assets"],
  ["/app/accounting/books", "Books"],
];

export default function AccountingTabs() {
  const path = usePathname();
  return (
    <nav aria-label="Accounting sections" className="mb-5 flex gap-1 overflow-x-auto border-b border-slate-200">
      {TABS.map(([href, label]) => {
        const on = href === "/app/accounting" ? path === href : path.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            aria-current={on ? "page" : undefined}
            className={`-mb-px whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium ${on ? "border-brand text-brand-dark" : "border-transparent text-slate-500 hover:text-slate-800"}`}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

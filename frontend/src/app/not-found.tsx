import Link from "next/link";

import Icon from "@/components/ui/Icon";

export default function NotFound() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 px-6">
      <div className="card max-w-md p-8 text-center">
        <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-soft text-brand">
          <Icon name="search" className="h-6 w-6" />
        </span>
        <h1 className="mt-4 text-2xl font-semibold text-slate-900">Page not found</h1>
        <p className="mt-2 text-slate-600">This page does not exist, or you do not have access to it.</p>
        <Link href="/app" className="btn btn-primary mt-6">Go to your dashboard</Link>
      </div>
    </main>
  );
}

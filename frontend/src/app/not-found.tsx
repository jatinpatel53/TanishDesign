import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-md px-6 py-16">
      <h1 className="text-2xl font-semibold text-brand">Page not found</h1>
      <p className="mt-4 text-slate-600">This page does not exist, or you do not have access to it.</p>
      <Link href="/app" className="mt-6 inline-block text-brand underline">Go to your dashboard</Link>
    </main>
  );
}

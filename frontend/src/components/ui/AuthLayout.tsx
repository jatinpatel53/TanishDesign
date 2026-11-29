import Link from "next/link";

import Icon, { type IconName } from "@/components/ui/Icon";

const POINTS: { icon: IconName; title: string; text: string }[] = [
  { icon: "box", title: "One trusted catalogue", text: "Approved module, inverter and BOS data with full version history." },
  { icon: "bolt", title: "Engineering you can explain", text: "String sizing and checks with every assumption on record." },
  { icon: "file", title: "Proposals clients sign", text: "Branded proposals and BOMs straight from the design." },
];

/** Split screen for sign-in, sign-up and invitations: brand story left, form right. */
export default function AuthLayout({ title, subtitle, children }: { title: string; subtitle?: React.ReactNode; children: React.ReactNode }) {
  return (
    <main className="grid min-h-screen lg:grid-cols-2">
      <section className="relative hidden overflow-hidden bg-gradient-to-br from-brand-dark via-brand to-teal-600 p-12 text-white lg:flex lg:flex-col">
        <div aria-hidden className="absolute -right-24 -top-24 h-80 w-80 rounded-full bg-sun/30 blur-3xl" />
        <Link href="/" className="relative flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/15 ring-1 ring-white/30">
            <Icon name="sun" className="h-6 w-6 text-amber-300" />
          </span>
          <span className="text-lg font-semibold">Tanish Solar Design Cloud</span>
        </Link>
        <div className="relative mt-auto max-w-md">
          <h2 className="text-3xl font-semibold leading-tight">Design, check and sell solar projects in one place.</h2>
          <ul className="mt-8 space-y-5">
            {POINTS.map((p) => (
              <li key={p.title} className="flex gap-4">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-white/15">
                  <Icon name={p.icon} className="h-5 w-5" />
                </span>
                <span>
                  <span className="block font-medium">{p.title}</span>
                  <span className="block text-sm text-teal-50/80">{p.text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative mt-12 text-xs text-teal-50/70">Hosted in India (Google Cloud, Mumbai). Your data stays private to your company.</p>
      </section>

      <section className="flex items-center justify-center bg-slate-50 px-6 py-12">
        <div className="w-full max-w-md">
          <Link href="/" className="mb-8 flex items-center gap-2 lg:hidden">
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-gradient-to-br from-sun to-amber-500 text-white">
              <Icon name="sun" className="h-5 w-5" />
            </span>
            <span className="font-semibold text-slate-900">Tanish Solar Design Cloud</span>
          </Link>
          <div className="card p-6 sm:p-8">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
            {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
            <div className="mt-6">{children}</div>
          </div>
        </div>
      </section>
    </main>
  );
}

import Link from "next/link";
import { redirect } from "next/navigation";

import Icon, { type IconName } from "@/components/ui/Icon";
import { getMe, getReadiness } from "@/lib/api";

export const dynamic = "force-dynamic";

const FEATURES: { icon: IconName; title: string; text: string }[] = [
  { icon: "box", title: "Approved product catalogue", text: "Modules, inverters, batteries and BOS with typed specifications, datasheets and a two-person approval step." },
  { icon: "truck", title: "Supplier prices with history", text: "Regional prices with validity dates. Old prices are kept, never overwritten, so every quote is traceable." },
  { icon: "upload", title: "Spreadsheet import", text: "Bring your existing price lists and product sheets in minutes, with every row checked before it is saved." },
  { icon: "bolt", title: "Engineering checks", text: "String sizing and inverter matching with clear warnings and the assumptions behind them." },
  { icon: "file", title: "Proposals and BOMs", text: "Branded customer proposals and bills of material that match the approved design exactly." },
  { icon: "shield", title: "Private and secure", text: "Each company's data is isolated, every change is logged, and everything runs on Google Cloud in Mumbai." },
];

export default async function Home() {
  if (await getMe()) redirect("/app");
  const ready = await getReadiness();
  const ok = ready?.status === "ready";

  return (
    <div className="min-h-screen bg-white">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <Link href="/" className="flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-gradient-to-br from-sun to-amber-500 text-white shadow-sm">
            <Icon name="sun" className="h-5 w-5" />
          </span>
          <span className="font-semibold text-slate-900">Tanish Solar Design Cloud</span>
        </Link>
        <nav className="flex items-center gap-2">
          <Link href="/login" className="btn btn-ghost">Sign in</Link>
          <Link href="/register" className="btn btn-primary">Create account</Link>
        </nav>
      </header>

      <section className="relative isolate overflow-hidden">
        <div aria-hidden className="absolute inset-x-0 top-0 -z-10 h-[32rem] bg-gradient-to-b from-brand-soft/60 to-white" />
        <div aria-hidden className="absolute right-[-8rem] top-[-6rem] -z-10 h-96 w-96 rounded-full bg-sun/20 blur-3xl" />
        <div className="mx-auto max-w-6xl px-6 pb-16 pt-12 text-center sm:pt-20">
          <p className="inline-flex items-center gap-2 rounded-full border border-brand/20 bg-white px-3 py-1 text-xs font-medium text-brand-dark shadow-sm">
            <Icon name="sun" className="h-3.5 w-3.5 text-amber-500" /> Built for Indian solar EPCs and installers
          </p>
          <h1 className="mx-auto mt-6 max-w-3xl text-4xl font-semibold tracking-tight text-slate-900 sm:text-5xl">
            Design, check and sell rooftop solar in one place
          </h1>
          <p className="mx-auto mt-5 max-w-2xl text-lg text-slate-600">
            Keep your catalogue and supplier prices in order, design systems your engineers can trust, and send proposals
            your customers understand.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Link href="/register" className="btn btn-primary px-5 py-3 text-base">
              Start free <Icon name="arrow" className="h-4 w-4" />
            </Link>
            <Link href="/login" className="btn btn-secondary px-5 py-3 text-base">Sign in</Link>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-6 pb-20">
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f) => (
            <div key={f.title} className="card card-body">
              <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-soft text-brand">
                <Icon name={f.icon} />
              </span>
              <h2 className="mt-4 font-semibold text-slate-900">{f.title}</h2>
              <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{f.text}</p>
            </div>
          ))}
        </div>
      </section>

      <footer className="border-t border-slate-200">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 py-6 text-sm text-slate-500">
          <span>© Tanish Solar Design Cloud</span>
          <span className="flex items-center gap-2" aria-live="polite">
            <span className={`inline-block h-2 w-2 rounded-full ${ok ? "bg-emerald-500" : "bg-red-500"}`} aria-hidden />
            {ready === null ? "Service unreachable" : ok ? "All systems working" : "Service starting"}
          </span>
        </div>
      </footer>
    </div>
  );
}

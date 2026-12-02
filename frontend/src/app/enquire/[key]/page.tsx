import type { Metadata } from "next";
import { notFound } from "next/navigation";

import EnquiryForm from "@/components/leads/EnquiryForm";
import Icon from "@/components/ui/Icon";
import { apiBaseUrl } from "@/lib/api";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Solar enquiry", robots: { index: false, follow: false } };

type Form = { organization_name: string; intro: string | null };

async function loadForm(key: string): Promise<Form | null> {
  if (!/^[A-Za-z0-9_-]{16,64}$/.test(key)) return null;
  const res = await fetch(`${apiBaseUrl()}/api/v1/public/lead-forms/${key}`, { cache: "no-store" }).catch(() => null);
  if (!res?.ok) return null;
  return (await res.json()) as Form;
}

/** The public enquiry page for one company. Linked from its website, social pages or a QR code. */
export default async function EnquirePage({ params }: { params: Promise<{ key: string }> }) {
  const { key } = await params;
  const form = await loadForm(key);
  if (!form) notFound();
  return (
    <main className="min-h-screen bg-gradient-to-b from-amber-50 to-slate-50 px-4 py-10">
      <div className="mx-auto max-w-xl space-y-6">
        <header className="text-center">
          <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-gradient-to-br from-sun to-amber-500 text-white shadow-sm">
            <Icon name="sun" className="h-6 w-6" />
          </span>
          <h1 className="mt-4 text-2xl font-semibold text-slate-900">{form.organization_name}</h1>
          <p className="mt-1 text-slate-600">{form.intro ?? "Tell us about your place and we will call you back with a solar plan and price."}</p>
        </header>
        <EnquiryForm formKey={key} company={form.organization_name} />
      </div>
    </main>
  );
}
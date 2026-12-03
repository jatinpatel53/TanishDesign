import { notFound } from "next/navigation";

import AccountingTabs from "@/components/accounting/AccountingTabs";
import Gstr2bBoard from "@/components/accounting/Gstr2bBoard";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import { type Gstr2bRecon, periodLabel } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "GSTR-2B matching" };

export default async function Gstr2bPage({ params }: { params: Promise<{ period: string }> }) {
  const { period } = await params;
  if (!/^\d{6}$/.test(period)) notFound();
  const { status } = await requireBooks(`/app/accounting/gst/2b/${period}`);
  const recon = status.features["gst.2b"] ? await serverGet<Gstr2bRecon>(`/accounting/gst/gstr2b/${period}`) : null;
  return (
    <>
      <PageHeader back={{ href: "/app/accounting/gst", label: "GST returns" }} title={`GSTR-2B matching · ${periodLabel(period)}`} description="Your suppliers' documents in GSTR-2B against the bills in your books, and your IMS actions." />
      <AccountingTabs />
      {recon ? <Gstr2bBoard recon={recon} /> : <p className="card card-body text-sm">GSTR-2B matching comes with Advanced accounting.</p>}
    </>
  );
}

import Link from "next/link";

import AccountingTabs from "@/components/accounting/AccountingTabs";
import { GstCalendarTable, GstSettings } from "@/components/accounting/GstBoard";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { AccountingSettings, GstCalendar } from "@/lib/accounting";
import { requireBooks } from "@/lib/accounting-server";

export const dynamic = "force-dynamic";
export const metadata = { title: "GST returns" };

function fyOf(d = new Date()): string {
  const y = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1;
  return `${y}-${String((y + 1) % 100).padStart(2, "0")}`;
}

export default async function GstPage({ searchParams }: { searchParams: Promise<{ fy?: string }> }) {
  const { status } = await requireBooks("/app/accounting/gst");
  const advanced = !!status.features["gst.2b"];
  const sp = await searchParams;
  const fy = sp.fy && /^\d{4}-\d{2}$/.test(sp.fy) ? sp.fy : fyOf();
  const [settings, cal] = await Promise.all([serverGet<AccountingSettings>("/accounting/settings"), serverGet<GstCalendar>(`/accounting/gst/calendar?fy=${fy}`)]);
  const y = Number(fy.slice(0, 4));
  const label = (n: number) => `${n}-${String((n + 1) % 100).padStart(2, "0")}`;
  return (
    <>
      <PageHeader
        title="GST returns"
        description="GSTR-1, GSTR-3B and CMP-08 prepared from your books, in the GST portal's JSON format. Check the file in the portal's offline tool, upload and file there, then record it here."
      />
      <AccountingTabs />
      {!settings || settings.gst_registration === "unregistered" ? (
        <p className="card card-body text-sm text-slate-600">Your books are set up as not registered for GST, so there are no returns to file.</p>
      ) : (
        <div className="space-y-4">
          <GstSettings settings={settings} />
          {cal && cal.periods.length > 0 && (
            <>
              <div className="flex items-center gap-2 text-sm">
                <Link href={`/app/accounting/gst?fy=${label(y - 1)}`} className="btn btn-ghost btn-sm">
                  ← {label(y - 1)}
                </Link>
                <span className="font-semibold">Financial year {fy}</span>
                <Link href={`/app/accounting/gst?fy=${label(y + 1)}`} className="btn btn-ghost btn-sm">
                  {label(y + 1)} →
                </Link>
              </div>
              <GstCalendarTable cal={cal} with2b={advanced && settings.gst_registration === "regular"} />
              {advanced && settings.gst_registration === "regular" && (
                <div className="card card-body flex flex-wrap items-center gap-3 text-sm">
                  <span className="font-semibold">Annual return for {fy}</span>
                  <Link className="btn btn-secondary btn-sm" href={`/app/accounting/gst/GSTR9/${fy}`}>
                    GSTR-9
                  </Link>
                  <Link className="btn btn-secondary btn-sm" href={`/app/accounting/gst/GSTR9C/${fy}`}>
                    GSTR-9C
                  </Link>
                  <span className="text-slate-500">Worksheets from your books, GSTR-2B and filed GSTR-3Bs, to fill on the portal.</span>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </>
  );
}

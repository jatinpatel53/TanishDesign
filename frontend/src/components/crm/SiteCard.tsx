import Link from "next/link";

import Icon from "@/components/ui/Icon";
import { fmtDecimal, ROOF_TYPE_LABEL, type Site } from "@/lib/crm";

export default function SiteCard({ site, showCustomer = false }: { site: Site; showCustomer?: boolean }) {
  const place = [site.city, site.region].filter(Boolean).join(", ");
  const facts = [
    site.roof_type ? ROOF_TYPE_LABEL[site.roof_type] : null,
    fmtDecimal(site.roof_area_m2, "m²"),
    fmtDecimal(site.monthly_consumption_kwh, "kWh a month"),
  ].filter(Boolean);
  return (
    <Link href={`/app/sites/${site.id}`} className="group flex gap-3 rounded-lg border border-slate-200 p-4 transition hover:border-brand hover:shadow-sm">
      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-sun-soft text-amber-700">
        <Icon name="map" className="h-5 w-5" />
      </span>
      <div className="min-w-0 flex-1">
        <p className="font-medium text-slate-900 group-hover:text-brand">
          {site.name}
          {site.status === "archived" && <span className="ml-2 text-xs font-normal text-slate-500">Archived</span>}
        </p>
        {showCustomer && <p className="text-sm text-slate-600">{site.customer_name}</p>}
        <p className="text-sm text-slate-500">{place || "Address not added"}</p>
        {facts.length > 0 && <p className="mt-1 text-xs text-slate-500">{facts.join(" · ")}</p>}
      </div>
      <Icon name="arrow" className="mt-1 h-4 w-4 shrink-0 text-slate-300 group-hover:text-brand" />
    </Link>
  );
}

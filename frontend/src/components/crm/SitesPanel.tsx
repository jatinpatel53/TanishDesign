import Link from "next/link";

import SiteCard from "@/components/crm/SiteCard";
import Icon from "@/components/ui/Icon";
import type { Site } from "@/lib/crm";

type Props = { customerId: string; sites: Site[] | null; canAdd: boolean };

export default function SitesPanel({ customerId, sites, canAdd }: Props) {
  return (
    <section className="card">
      <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div>
          <h2 className="section-title">Sites</h2>
          <p className="hint">Rooftops and grounds where a system can go.</p>
        </div>
        {canAdd && (
          <Link href={`/app/customers/${customerId}/sites/new`} className="btn btn-secondary btn-sm shrink-0 whitespace-nowrap">
            <Icon name="plus" className="h-4 w-4" />
            Add site
          </Link>
        )}
      </div>
      <div className="p-5">
        {sites === null ? (
          <p className="alert-error">Sites could not be loaded.</p>
        ) : sites.length === 0 ? (
          <p className="text-sm text-slate-500">
            No sites yet.{canAdd && " Add the address, roof and electricity connection after the site survey."}
          </p>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {sites.map((s) => (
              <SiteCard key={s.id} site={s} />
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

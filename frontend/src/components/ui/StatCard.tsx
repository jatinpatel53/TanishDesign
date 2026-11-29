import Link from "next/link";

import Icon, { type IconName } from "@/components/ui/Icon";

type Props = { label: string; value: number | string; icon: IconName; href?: string; hint?: string; tone?: "brand" | "sun" | "slate" };

const TONE = {
  brand: "bg-brand-soft text-brand",
  sun: "bg-sun-soft text-amber-700",
  slate: "bg-slate-100 text-slate-600",
};

export default function StatCard({ label, value, icon, href, hint, tone = "brand" }: Props) {
  const body = (
    <div className="card card-body flex items-start gap-4 transition-shadow hover:shadow-md">
      <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${TONE[tone]}`}>
        <Icon name={icon} />
      </span>
      <div className="min-w-0">
        <p className="text-sm text-slate-500">{label}</p>
        <p className="mt-0.5 text-2xl font-semibold tabular-nums text-slate-900">{value}</p>
        {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
      </div>
    </div>
  );
  return href ? <Link href={href} className="block rounded-xl focus-visible:outline-2 focus-visible:outline-brand">{body}</Link> : body;
}

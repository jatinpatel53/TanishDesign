import Icon from "@/components/ui/Icon";
import StatCard from "@/components/ui/StatCard";
import { day, money } from "@/lib/billing";
import { type Overview, STATUS_BADGE } from "@/lib/platform";

type Props = { o: Overview | null; onOpen: (tab: "companies" | "users" | "payments") => void };

export default function PlatformOverview({ o, onOpen }: Props) {
  if (!o) return <p className="alert-error">The overview could not be loaded. Refresh the page to try again.</p>;
  const collected = o.collected_30d.length ? o.collected_30d.map((m) => money(m.amount, m.currency_code)).join(" + ") : money("0", "INR");
  const alerts: string[] = [];
  if (o.subscriptions_past_due > 0) alerts.push(`${o.subscriptions_past_due} ${o.subscriptions_past_due === 1 ? "company has" : "companies have"} an overdue payment.`);
  if (o.failed_payment_messages_7d > 0) alerts.push(`${o.failed_payment_messages_7d} payment ${o.failed_payment_messages_7d === 1 ? "message" : "messages"} failed to process in the last 7 days.`);
  if (o.companies_suspended > 0) alerts.push(`${o.companies_suspended} ${o.companies_suspended === 1 ? "company is" : "companies are"} suspended.`);

  return (
    <div className="space-y-5">
      {alerts.length > 0 && (
        <div className="card card-body flex items-start gap-3 border-amber-200 bg-amber-50 text-sm text-amber-900">
          <Icon name="alert" className="mt-0.5 h-5 w-5 shrink-0" />
          <ul className="space-y-1">
            {alerts.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Companies" value={o.companies_active} icon="building" hint={`${o.companies_new_30d} new in 30 days · ${o.companies_suspended} suspended`} />
        <StatCard label="Active users" value={o.users_active} icon="users" hint={`${o.users_seen_7d} signed in this week · ${o.users_disabled} disabled`} />
        <StatCard
          label="Paying companies"
          value={o.subscriptions_paying}
          icon="card"
          tone="sun"
          hint={`${o.subscriptions_trial} on trial · ${o.subscriptions_granted} given free`}
        />
        <StatCard label="Collected (30 days)" value={collected} icon="activity" tone="sun" hint={`${o.failed_payments_30d} failed payments`} />
      </div>

      <div className="card">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <h3 className="font-semibold text-slate-900">Newest companies</h3>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => onOpen("companies")}>
            All companies
            <Icon name="arrow" className="h-4 w-4" />
          </button>
        </div>
        <ul className="divide-y divide-slate-100">
          {o.recent_companies.length === 0 && <li className="px-5 py-3 text-sm text-slate-500">No companies yet.</li>}
          {o.recent_companies.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-3 px-5 py-3 text-sm">
              <span className="font-medium text-slate-900">{c.name}</span>
              <span className="flex items-center gap-3">
                <span className={`rounded-full px-2 py-0.5 text-xs font-semibold capitalize ring-1 ring-inset ${STATUS_BADGE[c.status] ?? ""}`}>{c.status}</span>
                <span className="text-slate-500">{day(c.created_at)}</span>
              </span>
            </li>
          ))}
        </ul>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <button type="button" className="btn btn-secondary justify-center" onClick={() => onOpen("companies")}>
          <Icon name="building" className="h-4 w-4" /> Manage companies
        </button>
        <button type="button" className="btn btn-secondary justify-center" onClick={() => onOpen("users")}>
          <Icon name="users" className="h-4 w-4" /> Manage users
        </button>
        <button type="button" className="btn btn-secondary justify-center" onClick={() => onOpen("payments")}>
          <Icon name="card" className="h-4 w-4" /> Check payments
        </button>
      </div>
    </div>
  );
}

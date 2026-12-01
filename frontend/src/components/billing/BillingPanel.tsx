"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import Icon from "@/components/ui/Icon";
import {
  type Billing,
  type LimitKey,
  type Plan,
  LIMIT_LABEL,
  SUB_STATUS,
  day,
  limitText,
  money,
  priceLabel,
} from "@/lib/billing";
import { apiPost, describeError } from "@/lib/client";

type Props = { billing: Billing; canManage: boolean; checkoutId: string | null };

const KEYS: LimitKey[] = ["members", "active_projects", "documents_per_month"];

function Meter({ k, allowed, used }: { k: LimitKey; allowed: number | null; used: number }) {
  const pct = allowed ? Math.min(100, Math.round((used / allowed) * 100)) : 0;
  const tone = allowed === null ? "bg-brand" : pct >= 100 ? "bg-red-500" : pct >= 80 ? "bg-amber-500" : "bg-brand";
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span className="font-medium text-slate-700">{LIMIT_LABEL[k]}</span>
        <span className="tabular-nums text-slate-600">
          {used.toLocaleString("en-IN")} <span className="text-slate-400">of</span> {limitText(allowed)}
        </span>
      </div>
      <div
        className="mt-1.5 h-2 overflow-hidden rounded-full bg-slate-100"
        role="meter"
        aria-label={LIMIT_LABEL[k]}
        aria-valuemin={0}
        aria-valuemax={allowed ?? used}
        aria-valuenow={used}
      >
        <div className={`h-full rounded-full ${tone}`} style={{ width: allowed === null ? "4%" : `${Math.max(pct, used ? 3 : 0)}%` }} />
      </div>
      {allowed !== null && used >= allowed && (
        <p className="mt-1 text-xs text-red-700">Limit reached. Choose a bigger plan to add more.</p>
      )}
    </div>
  );
}

function PlanLimits({ p }: { p: Plan }) {
  return (
    <ul className="mt-3 space-y-1.5 text-sm text-slate-600">
      {([
        ["members", p.max_members],
        ["active_projects", p.max_active_projects],
        ["documents_per_month", p.max_documents_per_month],
      ] as const).map(([k, v]) => (
        <li key={k} className="flex items-center gap-2">
          <Icon name="check" className="h-4 w-4 shrink-0 text-brand" />
          <span>
            <span className="font-medium text-slate-800">{limitText(v)}</span>{" "}
            {k === "members" ? "team members" : k === "active_projects" ? "active projects" : "documents a month"}
          </span>
        </li>
      ))}
    </ul>
  );
}

export default function BillingPanel({ billing, canManage, checkoutId }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const { plan, subscription: sub, open_checkout: checkout } = billing;
  const currentCode = sub?.plan_code ?? (billing.source === "default_plan" ? plan?.code : null);

  async function run<T>(key: string, fn: () => Promise<{ ok: true; data: T } | { ok: false; error: { code: string; message: string; details?: unknown } }>, after?: (d: T) => void) {
    setBusy(key);
    setError(null);
    setNotice(null);
    const res = await fn();
    setBusy(null);
    if (!res.ok) return setError(describeError(res.error));
    after?.(res.data);
    router.refresh();
  }

  const choose = (p: Plan) =>
    run<{ billing: Billing; checkout_url: string | null }>(`plan:${p.code}`, () => apiPost("/organization/billing/subscribe", { plan_code: p.code }), (d) => {
      if (d.checkout_url) window.location.assign(d.checkout_url);
      else setNotice(`You are now on the ${p.name} plan.`);
    });

  const cancel = () => {
    if (!sub) return;
    run("cancel", () => apiPost("/organization/billing/cancel", { lock_version: sub.lock_version }), () =>
      setNotice(`Your plan stays active until ${day(sub.current_period_end)} and will not renew.`),
    );
  };

  const testPay = (outcome: "paid" | "failed") => {
    if (!checkout) return;
    run<Billing>(`pay:${outcome}`, () => apiPost(`/organization/billing/test-checkout/${checkout.id}`, { outcome }), (b) => {
      setNotice(
        outcome === "paid"
          ? `Payment received. You are on the ${b.subscription?.plan_name ?? checkout.plan_name} plan.`
          : "The test payment was declined. Your plan has not changed.",
      );
      if (checkoutId) router.replace("/app/billing");
    });
  };

  const status = sub ? SUB_STATUS[sub.status] : null;
  const paidActive = sub?.status === "active" && !!plan && Number(plan.price_amount) > 0;

  return (
    <div className="space-y-6">
      {error && <p role="alert" className="alert-error">{error}</p>}
      {notice && <p role="status" className="alert-success">{notice}</p>}

      {sub?.status === "past_due" && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <Icon name="alert" className="mt-0.5 h-5 w-5 shrink-0" />
          <p>
            The last payment for this plan did not go through. The plan keeps working for 7 days after{" "}
            {day(sub.current_period_end)} while the payment is retried. After that the company moves to the free plan.
          </p>
        </div>
      )}

      {checkout && (
        <div className={`card card-body ${checkoutId === checkout.id ? "ring-2 ring-brand" : ""}`}>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Checkout waiting for payment</p>
              <p className="mt-1 text-lg font-semibold text-slate-900">{checkout.plan_name}</p>
              <p className="text-sm text-slate-600">
                The new plan starts as soon as the payment is confirmed. Until then nothing changes.
              </p>
            </div>
            {billing.test_mode && canManage && (
              <div className="flex flex-wrap gap-2">
                <button type="button" className="btn btn-primary" disabled={!!busy} onClick={() => testPay("paid")}>
                  {busy === "pay:paid" ? "Paying…" : "Pay (test)"}
                </button>
                <button type="button" className="btn btn-secondary" disabled={!!busy} onClick={() => testPay("failed")}>
                  Decline (test)
                </button>
              </div>
            )}
          </div>
          {!billing.test_mode && (
            <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
              The payment is taken on {billing.provider === "razorpay" ? "Razorpay's" : "the provider's"} secure page. If
              you closed it before paying, choose the plan again below for a fresh payment link; the old link stops
              working.
            </p>
          )}
          {billing.test_mode && (
            <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
              Test mode: no real payment provider is connected yet, so no money moves. These buttons send the same signed
              payment message a provider would.
            </p>
          )}
        </div>
      )}

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_1fr]">
        <section className="card card-body" aria-labelledby="current-plan">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Current plan</p>
              <h2 id="current-plan" className="mt-1 text-xl font-semibold text-slate-900">
                {plan ? plan.name : "No plan needed"}
              </h2>
              {plan && <p className="text-sm text-slate-600">{priceLabel(plan)}</p>}
            </div>
            {status && (
              <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${status.cls}`}>{status.label}</span>
            )}
          </div>
          <div className="mt-4 text-sm text-slate-600">
            {billing.source === "unlimited" && <p>Plans are not set up yet, so nothing is limited.</p>}
            {billing.source === "default_plan" && <p>Every company starts on this plan. Choose a plan below to raise the limits.</p>}
            {sub && (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-2">
                <dt className="text-slate-500">{sub.status === "trialing" ? "Trial started" : "Period started"}</dt>
                <dd className="text-slate-800">{day(sub.current_period_start)}</dd>
                <dt className="text-slate-500">
                  {sub.cancel_at_period_end ? "Ends on" : sub.status === "trialing" ? "Trial ends" : "Renews on"}
                </dt>
                <dd className="text-slate-800">{day(sub.current_period_end)}</dd>
              </dl>
            )}
            {sub?.cancel_at_period_end && (
              <p className="mt-3 rounded-lg bg-slate-50 p-3">
                This plan will not renew. On {day(sub.current_period_end)} the company moves to the free plan.
              </p>
            )}
          </div>
          {sub && canManage && !sub.cancel_at_period_end && (
            <button type="button" className="btn btn-danger btn-sm mt-4" disabled={!!busy} onClick={cancel}>
              {busy === "cancel" ? "Cancelling…" : "Cancel at end of period"}
            </button>
          )}
        </section>

        <section className="card card-body space-y-5" aria-labelledby="usage">
          <h2 id="usage" className="text-base font-semibold text-slate-900">
            Usage
          </h2>
          {KEYS.map((k) => (
            <Meter key={k} k={k} allowed={billing.limits[k].allowed} used={billing.limits[k].used} />
          ))}
          <p className="text-xs text-slate-500">
            Pending invitations count as members. Projects that are completed or cancelled do not count. Documents reset on
            the first of each month.
          </p>
        </section>
      </div>

      {billing.plans.length > 0 && (
        <section aria-labelledby="plans">
          <h2 id="plans" className="mb-3 text-base font-semibold text-slate-900">
            Plans
          </h2>
          {!canManage && <p className="mb-3 text-sm text-slate-600">Only owners and admins can change the plan.</p>}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {billing.plans.map((p) => {
              const current = p.code === currentCode;
              const trial = billing.trial_available && p.trial_days > 0 && Number(p.price_amount) > 0;
              return (
                <div key={p.id} className={`card card-body flex flex-col ${current ? "ring-2 ring-brand" : ""}`}>
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="font-semibold text-slate-900">{p.name}</h3>
                    {current && <span className="rounded-full bg-brand-soft px-2 py-0.5 text-xs font-semibold text-brand-dark">Current</span>}
                  </div>
                  <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{priceLabel(p)}</p>
                  {p.description && <p className="mt-1 text-sm text-slate-600">{p.description}</p>}
                  <PlanLimits p={p} />
                  <div className="mt-auto pt-5">
                    {trial && <p className="mb-2 text-xs font-medium text-sky-700">Starts with a {p.trial_days}-day free trial</p>}
                    {canManage && !current && paidActive && Number(p.price_amount) === 0 ? (
                      <p className="text-xs text-slate-500">
                        To move to this plan, cancel your current plan. The change happens when the paid period ends.
                      </p>
                    ) : canManage && !current && (
                      <button type="button" className="btn btn-primary w-full" disabled={!!busy} onClick={() => choose(p)}>
                        {busy === `plan:${p.code}` ? "Starting…" : trial ? "Start free trial" : Number(p.price_amount) === 0 ? "Switch to this plan" : "Choose plan"}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {billing.payments && (
        <section className="card overflow-hidden" aria-labelledby="payments">
          <h2 id="payments" className="px-5 pt-5 text-base font-semibold text-slate-900 sm:px-6">
            Payments
          </h2>
          {billing.payments.length === 0 ? (
            <p className="px-5 pb-5 pt-2 text-sm text-slate-500 sm:px-6">No payments yet.</p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Amount</th>
                    <th>Status</th>
                    <th>Period</th>
                    <th>Reference</th>
                  </tr>
                </thead>
                <tbody>
                  {billing.payments.map((x) => (
                    <tr key={x.id}>
                      <td className="whitespace-nowrap">{day(x.paid_at ?? x.created_at)}</td>
                      <td className="whitespace-nowrap tabular-nums">{money(x.amount, x.currency_code)}</td>
                      <td className="capitalize">
                        {x.status}
                        {x.failure_reason && <span className="block text-xs text-slate-500">{x.failure_reason.replaceAll("_", " ")}</span>}
                      </td>
                      <td className="whitespace-nowrap text-slate-600">
                        {x.period_start ? `${day(x.period_start)} – ${day(x.period_end)}` : "—"}
                      </td>
                      <td className="font-mono text-xs text-slate-500">{x.provider_payment_id}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}

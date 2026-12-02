import { ORDER_LABEL, ORDER_TONE, type OrderStatus, SUPPLIER_ORDER_LABEL, type Timeline, badge, when } from "@/lib/market";

export function OrderBadge({ status, side = "buyer" }: { status: OrderStatus; side?: "buyer" | "supplier" }) {
  const label = side === "supplier" ? SUPPLIER_ORDER_LABEL[status] : ORDER_LABEL[status];
  return <span className={`${badge} ${ORDER_TONE[status]}`}>{label}</span>;
}

const STEPS: [keyof Timeline, string][] = [
  ["created_at", "Ordered"],
  ["paid_at", "Paid"],
  ["accepted_at", "Accepted by supplier"],
  ["shipped_at", "Shipped"],
  ["disputed_at", "Problem reported"],
  ["delivered_at", "Delivered"],
  ["settled_at", "Supplier paid"],
  ["refunded_at", "Refunded"],
  ["cancelled_at", "Cancelled"],
];

export function OrderTimeline({ t }: { t: Timeline }) {
  return (
    <ol className="space-y-1 text-sm">
      {STEPS.filter(([k]) => t[k]).map(([k, label]) => (
        <li key={k} className="flex justify-between gap-4">
          <span className="text-slate-700">{label}</span>
          <span className="tabular-nums text-slate-500">{when(t[k])}</span>
        </li>
      ))}
    </ol>
  );
}

import { ORDER_LABEL, type OrderStatus, REQUEST_LABEL, type RequestStatus, TONE } from "@/lib/procurement";

const base = "inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset";

export function RequestBadge({ status }: { status: RequestStatus }) {
  return <span className={`${base} ${TONE[status]}`}>{REQUEST_LABEL[status]}</span>;
}

export function OrderBadge({ status }: { status: OrderStatus }) {
  return <span className={`${base} ${TONE[status]}`}>{ORDER_LABEL[status]}</span>;
}

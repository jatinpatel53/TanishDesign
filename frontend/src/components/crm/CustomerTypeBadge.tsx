import { CUSTOMER_TYPE_LABEL, CUSTOMER_TYPE_TONE, type CustomerType } from "@/lib/crm";

export default function CustomerTypeBadge({ type }: { type: CustomerType }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${CUSTOMER_TYPE_TONE[type]}`}>
      {CUSTOMER_TYPE_LABEL[type]}
    </span>
  );
}

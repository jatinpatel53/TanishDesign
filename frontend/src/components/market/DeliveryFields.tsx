"use client";

export type Delivery = { delivery_address: string; contact_name: string; contact_phone: string; note: string };
export const emptyDelivery: Delivery = { delivery_address: "", contact_name: "", contact_phone: "", note: "" };

/** Where the supplier ships to, and who receives it. */
export default function DeliveryFields({ value, onChange }: { value: Delivery; onChange: (d: Delivery) => void }) {
  const set = (k: keyof Delivery) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => onChange({ ...value, [k]: e.target.value });
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="field-label sm:col-span-2">
        Delivery address
        <textarea required rows={2} maxLength={1000} value={value.delivery_address} onChange={set("delivery_address")} className="input" />
      </label>
      <label className="field-label">
        Receiver&apos;s name
        <input required maxLength={200} value={value.contact_name} onChange={set("contact_name")} className="input" />
      </label>
      <label className="field-label">
        Receiver&apos;s phone
        <input required type="tel" maxLength={40} value={value.contact_phone} onChange={set("contact_phone")} className="input" />
      </label>
      <label className="field-label sm:col-span-2">
        Note to the supplier (optional)
        <input maxLength={1000} value={value.note} onChange={set("note")} className="input" />
      </label>
    </div>
  );
}

export const deliveryBody = (d: Delivery) => ({
  delivery_address: d.delivery_address.trim(),
  contact_name: d.contact_name.trim(),
  contact_phone: d.contact_phone.trim(),
  note: d.note.trim() || null,
});

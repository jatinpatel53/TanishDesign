import { formatSpecValue, type SpecField } from "@/lib/catalogue";

type Props = { fields: SpecField[]; spec: Record<string, unknown> };

/** Every field of the category, with "Unknown" for values nobody has entered. */
export default function SpecTable({ fields, spec }: Props) {
  const known = new Set(fields.map((f) => f.key));
  const extra = Object.keys(spec).filter((k) => !known.has(k)); // fields since removed from the category
  return (
    <dl className="mt-3 grid gap-x-6 gap-y-2 rounded-lg border border-slate-200 p-4 text-sm sm:grid-cols-2">
      {fields.map((f) => (
        <div key={f.key} className="flex justify-between gap-3 border-b border-slate-100 pb-1">
          <dt className="text-slate-600">{f.label}</dt>
          <dd className={spec[f.key] === undefined ? "text-slate-400" : "font-medium"}>{formatSpecValue(f, spec[f.key])}</dd>
        </div>
      ))}
      {extra.map((k) => (
        <div key={k} className="flex justify-between gap-3 border-b border-slate-100 pb-1">
          <dt className="text-slate-600">{k}</dt>
          <dd className="font-medium">{formatSpecValue(undefined, spec[k])}</dd>
        </div>
      ))}
    </dl>
  );
}

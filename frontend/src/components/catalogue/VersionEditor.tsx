"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import DatasheetLink from "@/components/catalogue/DatasheetLink";
import type { SpecField, Version } from "@/lib/catalogue";
import { apiPatch, apiPost, describeError } from "@/lib/client";
import { uploadFile } from "@/lib/upload";

const input = "mt-1 w-full rounded-md border px-2 py-1.5";

type Props = { productId: string; version: Version; fields: SpecField[] };
type Values = Record<string, string>;

/** Stored values as form strings: "" means unknown. */
function toForm(fields: SpecField[], spec: Version["specification"]): Values {
  return Object.fromEntries(fields.map((f) => [f.key, spec[f.key] === undefined ? "" : String(spec[f.key])]));
}

/** Form strings back to typed values. Unknown values are left out, never sent as 0 or "". */
function toSpec(fields: SpecField[], values: Values): { spec: Record<string, unknown>; bad: string[] } {
  const spec: Record<string, unknown> = {};
  const bad: string[] = [];
  for (const f of fields) {
    const raw = (values[f.key] ?? "").trim();
    if (!raw) continue;
    if (f.type === "number" || f.type === "integer") {
      const n = Number(raw);
      if (!Number.isFinite(n) || (f.type === "integer" && !Number.isInteger(n))) bad.push(f.label);
      else spec[f.key] = n;
    } else if (f.type === "boolean") {
      spec[f.key] = raw === "true";
    } else {
      spec[f.key] = raw;
    }
  }
  return { spec, bad };
}

export default function VersionEditor({ productId, version, fields }: Props) {
  const router = useRouter();
  const [values, setValues] = useState<Values>(() => toForm(fields, version.specification));
  const [source, setSource] = useState(version.source_reference ?? "");
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [missing, setMissing] = useState<string[]>(version.missing_required);
  const base = `/catalogue/products/${productId}/versions/${version.id}`;
  const labelOf = (key: string) => fields.find((f) => f.key === key)?.label ?? key;

  function change(key: string, v: string) {
    setValues((prev) => ({ ...prev, [key]: v }));
    setDirty(true);
    setSaved(false);
  }

  async function save(): Promise<boolean> {
    const { spec, bad } = toSpec(fields, values);
    if (bad.length) {
      setError(`These values are not valid numbers: ${bad.join(", ")}`);
      return false;
    }
    const res = await apiPatch<{ versions: Version[] }>(base, {
      specification: spec,
      source_reference: source.trim() || null,
    });
    if (!res.ok) {
      setError(describeError(res.error));
      return false;
    }
    const v = res.data.versions.find((x) => x.id === version.id);
    if (v) setMissing(v.missing_required);
    setDirty(false);
    return true;
  }

  async function onSave() {
    setBusy("save");
    setError(null);
    const ok = await save();
    setBusy(null);
    if (ok) {
      setSaved(true);
      router.refresh();
    }
  }

  async function onSubmit() {
    setBusy("submit");
    setError(null);
    if (dirty && !(await save())) return setBusy(null);
    const res = await apiPost(`${base}/submit`);
    setBusy(null);
    if (!res.ok) {
      if (res.error.code === "specification_incomplete" && Array.isArray(res.error.details)) {
        const keys = res.error.details as string[];
        setMissing(keys);
        return setError(`Fill in the required fields first: ${keys.map(labelOf).join(", ")}`);
      }
      return setError(describeError(res.error));
    }
    router.refresh();
  }

  async function onDatasheet(file: File | undefined) {
    if (!file) return;
    setBusy("upload");
    setError(null);
    const up = await uploadFile("datasheet", file);
    if (!up.ok) {
      setBusy(null);
      return setError(describeError(up.error));
    }
    const res = await apiPatch(base, { datasheet_file_id: up.data.id });
    setBusy(null);
    if (!res.ok) return setError(describeError(res.error));
    router.refresh();
  }

  async function removeDatasheet() {
    setBusy("upload");
    setError(null);
    const res = await apiPatch(base, { datasheet_file_id: null });
    setBusy(null);
    if (!res.ok) return setError(describeError(res.error));
    router.refresh();
  }

  const missingSet = new Set(missing);

  return (
    <div className="mt-4">
      <p className="text-sm text-slate-500">
        Leave a value empty if you don&apos;t know it. Fields marked * must be filled in before review.
      </p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        {fields.map((f) => {
          const id = `spec-${f.key}`;
          const flagged = missingSet.has(f.key);
          const cls = `${input} ${flagged ? "border-amber-500 bg-amber-50" : "border-slate-300"}`;
          const label = `${f.label}${f.unit ? ` (${f.unit})` : ""}${f.required ? " *" : ""}`;
          return (
            <div key={f.key} className="text-sm">
              <label htmlFor={id} className="text-slate-700">{label}</label>
              {f.type === "enum" ? (
                <select id={id} value={values[f.key]} onChange={(e) => change(f.key, e.target.value)} className={cls}>
                  <option value="">Unknown</option>
                  {f.choices.map((c) => <option key={c} value={c}>{c.replaceAll("_", " ")}</option>)}
                </select>
              ) : f.type === "boolean" ? (
                <select id={id} value={values[f.key]} onChange={(e) => change(f.key, e.target.value)} className={cls}>
                  <option value="">Unknown</option>
                  <option value="true">Yes</option>
                  <option value="false">No</option>
                </select>
              ) : f.type === "text" ? (
                <input id={id} value={values[f.key]} maxLength={500} onChange={(e) => change(f.key, e.target.value)} className={cls} />
              ) : (
                <input
                  id={id}
                  type="number"
                  inputMode="decimal"
                  step={f.type === "integer" ? 1 : "any"}
                  min={f.min ?? undefined}
                  max={f.max ?? undefined}
                  value={values[f.key]}
                  onChange={(e) => change(f.key, e.target.value)}
                  className={cls}
                />
              )}
            </div>
          );
        })}
      </div>

      <label className="mt-6 block text-sm">
        <span className="text-slate-700">Source of this data *</span>
        <input
          value={source}
          maxLength={500}
          placeholder="e.g. Manufacturer datasheet rev 3, March 2026"
          onChange={(e) => {
            setSource(e.target.value);
            setDirty(true);
            setSaved(false);
          }}
          className={`${input} border-slate-300`}
        />
      </label>

      <div className="mt-4 text-sm">
        <span className="text-slate-700">Datasheet (PDF, up to 25 MB)</span>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          {version.datasheet_file_id ? (
            <>
              <DatasheetLink fileId={version.datasheet_file_id} />
              <button type="button" onClick={removeDatasheet} disabled={busy !== null} className="text-red-700 hover:underline disabled:opacity-50">
                Remove
              </button>
            </>
          ) : (
            <span className="text-slate-500">None attached</span>
          )}
          <label className="cursor-pointer rounded-md border border-slate-300 px-3 py-1.5 hover:bg-slate-50">
            {busy === "upload" ? "Uploading…" : version.datasheet_file_id ? "Replace" : "Upload PDF"}
            <input
              type="file"
              accept="application/pdf"
              className="sr-only"
              disabled={busy !== null}
              onChange={(e) => {
                void onDatasheet(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
        </div>
      </div>

      {error && <p role="alert" className="mt-4 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {saved && !error && <p role="status" className="mt-4 text-sm text-emerald-700">Saved.</p>}

      <div className="mt-5 flex flex-wrap gap-3">
        <button
          type="button"
          onClick={onSave}
          disabled={busy !== null || !dirty}
          className="rounded-md border border-slate-300 px-4 py-2 text-sm hover:bg-slate-50 disabled:opacity-50"
        >
          {busy === "save" ? "Saving…" : "Save draft"}
        </button>
        <button
          type="button"
          onClick={onSubmit}
          disabled={busy !== null}
          className="rounded-md bg-brand px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
        >
          {busy === "submit" ? "Sending…" : "Send for review"}
        </button>
      </div>
    </div>
  );
}

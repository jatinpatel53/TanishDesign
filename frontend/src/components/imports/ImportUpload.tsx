"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPost, describeError } from "@/lib/client";
import { importContentType, type ImportJob } from "@/lib/imports";
import { uploadFile } from "@/lib/upload";

const MAX_MB = 20;

export default function ImportUpload() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const file = (form.elements.namedItem("file") as HTMLInputElement).files?.[0];
    setError(null);
    if (!file) return setError("Choose a CSV or Excel file first.");
    const type = importContentType(file.name);
    if (!type) return setError("Only .csv and .xlsx files can be imported.");
    if (file.size > MAX_MB * 1024 * 1024) return setError(`The file is larger than ${MAX_MB} MB. Split it into parts.`);

    setBusy("Uploading…");
    const up = await uploadFile("catalogue_import", file, type);
    if (!up.ok) {
      setBusy(null);
      return setError(describeError(up.error));
    }
    setBusy("Checking rows…");
    const job = await apiPost<ImportJob>("/catalogue/imports", { file_id: up.data.id });
    if (!job.ok) {
      setBusy(null);
      return setError(describeError(job.error));
    }
    router.push(`/app/catalogue/import/${job.data.id}`);
  }

  return (
    <form onSubmit={submit} className="mt-4 flex flex-wrap items-end gap-3">
      <label className="field-label flex-1">
        CSV or Excel file
        <span className="hint block font-normal">Up to {MAX_MB} MB and 5,000 rows.</span>
        <input
          name="file"
          type="file"
          accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          className="mt-2 block w-full rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-sm text-slate-600 file:mr-3 file:rounded-md file:border-0 file:bg-brand file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-white hover:border-brand"
          disabled={busy !== null}
        />
      </label>
      <button
        type="submit"
        disabled={busy !== null}
        className="btn btn-primary"
      >
        {busy ?? "Upload and check"}
      </button>
      {error && (
        <p role="alert" className="w-full text-sm text-red-700">
          {error}
        </p>
      )}
    </form>
  );
}

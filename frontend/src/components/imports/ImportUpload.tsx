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
      <label className="flex flex-col text-sm">
        <span className="text-slate-600">CSV or Excel file (up to {MAX_MB} MB, 5,000 rows)</span>
        <input
          name="file"
          type="file"
          accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          className="mt-1 text-sm"
          disabled={busy !== null}
        />
      </label>
      <button
        type="submit"
        disabled={busy !== null}
        className="rounded-md bg-brand px-3 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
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

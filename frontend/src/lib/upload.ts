"use client";

import { apiPost, type Result } from "@/lib/client";

export type StoredFile = {
  id: string;
  purpose: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  status: "pending" | "ready" | "rejected" | "expired";
  rejection_reason: string | null;
  download_url: string | null;
};

type Created = { file: StoredFile; upload: { method: string; url: string; headers: Record<string, string> } };

/** Request a signed upload, send the bytes straight to storage, then ask the API to verify them. */
export async function uploadFile(purpose: string, file: File, contentType?: string): Promise<Result<StoredFile>> {
  const type = contentType ?? (file.type || "application/octet-stream");
  const created = await apiPost<Created>("/organization/files", {
    purpose,
    filename: file.name,
    content_type: type,
    size_bytes: file.size,
  });
  if (!created.ok) return created;
  const { upload } = created.data;
  try {
    const body = type === file.type ? file : new Blob([file], { type });
    const res = await fetch(upload.url, { method: upload.method, headers: upload.headers, body });
    if (!res.ok) return { ok: false, error: { code: "upload_failed", message: `Storage refused the upload (${res.status})` } };
  } catch {
    return { ok: false, error: { code: "upload_failed", message: "Could not reach file storage. Check your connection." } };
  }
  return apiPost<StoredFile>(`/organization/files/${created.data.file.id}/complete`);
}

"use client";

export type ApiError = { code: string; message: string; details?: { loc: (string | number)[]; msg: string }[] };

function csrfToken(): string {
  const m = document.cookie.match(/(?:^|;\s*)tsdc_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

/** Browser-side call through the same-origin /api proxy, with the CSRF header attached. */
export async function apiPost<T>(path: string, body?: unknown): Promise<{ ok: true; data: T } | { ok: false; error: ApiError }> {
  const res = await fetch(`/api/v1${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken() },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
  });
  if (res.status === 204) return { ok: true, data: undefined as T };
  const json = await res.json().catch(() => ({ code: "network_error", message: "Unexpected response" }));
  return res.ok ? { ok: true, data: json as T } : { ok: false, error: json as ApiError };
}

export function describeError(e: ApiError): string {
  if (e.code === "validation_error" && e.details?.length) {
    return e.details
      .map((d) => `${String(d.loc[d.loc.length - 1]).replace("_", " ")}: ${d.msg}`)
      .join(". ");
  }
  return e.message;
}

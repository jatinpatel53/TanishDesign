"use client";

type FieldError = { loc: (string | number)[]; msg: string };
/** details is a list of FieldError for validation_error; other codes use their own shape. */
export type ApiError = { code: string; message: string; details?: unknown };

function csrfToken(): string {
  const m = document.cookie.match(/(?:^|;\s*)tsdc_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

export type Result<T> = { ok: true; data: T } | { ok: false; error: ApiError };

/** Browser-side call through the same-origin /api proxy, with the CSRF header attached. */
export async function apiCall<T>(method: string, path: string, body?: unknown): Promise<Result<T>> {
  const res = await fetch(`/api/v1${path}`, {
    method,
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken() },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
  });
  if (res.status === 204) return { ok: true, data: undefined as T };
  const json = await res.json().catch(() => ({ code: "network_error", message: "Unexpected response" }));
  return res.ok ? { ok: true, data: json as T } : { ok: false, error: json as ApiError };
}

export const apiPost = <T,>(path: string, body?: unknown) => apiCall<T>("POST", path, body);
export const apiGet = <T,>(path: string) => apiCall<T>("GET", path);

/** Only same-site relative paths are allowed as post-login destinations. */
export function safeNext(): string {
  const next = new URLSearchParams(window.location.search).get("next");
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/app";
}

export function describeError(e: ApiError): string {
  if (e.code === "validation_error" && Array.isArray(e.details) && e.details.length) {
    return (e.details as FieldError[])
      .map((d) => `${String(d.loc[d.loc.length - 1]).replaceAll("_", " ")}: ${d.msg}`)
      .join(". ");
  }
  return e.message;
}
export const apiPatch = <T,>(path: string, body?: unknown) => apiCall<T>("PATCH", path, body);
export const apiPut = <T,>(path: string, body?: unknown) => apiCall<T>("PUT", path, body);

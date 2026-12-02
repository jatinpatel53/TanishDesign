import { cookies } from "next/headers";
import { cache } from "react";

/** Server-side API base URL (Cloud Run service URL in hosted environments). */
export function apiBaseUrl(): string {
  return process.env.API_BASE_URL ?? "http://localhost:8000";
}

export type Readiness = {
  status: "ready" | "not_ready";
  checks: Record<string, string>;
};

export type Me = {
  user: { id: string; email: string; full_name: string };
  active_organization_id: string | null;
  memberships: {
    organization_id: string;
    organization_name: string;
    organization_slug: string;
    role: string;
    organization_kind: "company" | "supplier";
  }[];
  platform_admin: boolean;
  tsd_stock: boolean;
};

export async function getReadiness(): Promise<Readiness | null> {
  try {
    const res = await fetch(`${apiBaseUrl()}/readyz`, { cache: "no-store" });
    return (await res.json()) as Readiness;
  } catch {
    return null;
  }
}

export type Member = {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  joined_at: string;
};

export type Invitation = { id: string; email: string; role: string; status: string; expires_at: string; created_at: string };

/** Server-side GET to the API with the browser's cookies. Returns null on 401/403. */
export async function serverGet<T>(path: string): Promise<T | null> {
  const jar = await cookies();
  const res = await fetch(`${apiBaseUrl()}/api/v1${path}`, {
    headers: { cookie: jar.toString() },
    cache: "no-store",
  });
  if (res.status === 401 || res.status === 403 || res.status === 409) return null;
  if (!res.ok) throw new Error(`API error ${res.status}`);
  return (await res.json()) as T;
}

/** The signed-in user, or null. */
export const getMe = cache(() => serverGet<Me>("/auth/me")); // one lookup per request

/** True when the signed-in user is the platform owner. Comes with /auth/me, so it costs no extra call.
 *  The platform endpoints still check on every request; this only decides what to show. */
export const isPlatformAdmin = cache(async () => (await getMe())?.platform_admin ?? false);

export type AuditEvent = {
  id: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  actor: { user_id: string; email: string; full_name: string } | null;
  request_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
};

export type AuditPage = { items: AuditEvent[]; next_cursor: string | null };

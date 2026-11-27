import { cookies } from "next/headers";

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
  memberships: { organization_id: string; organization_name: string; organization_slug: string; role: string }[];
};

export async function getReadiness(): Promise<Readiness | null> {
  try {
    const res = await fetch(`${apiBaseUrl()}/readyz`, { cache: "no-store" });
    return (await res.json()) as Readiness;
  } catch {
    return null;
  }
}

/** The signed-in user, or null. Forwards the browser's cookies to the API. */
export async function getMe(): Promise<Me | null> {
  const jar = await cookies();
  const res = await fetch(`${apiBaseUrl()}/api/v1/auth/me`, {
    headers: { cookie: jar.toString() },
    cache: "no-store",
  });
  if (res.status === 401) return null;
  if (!res.ok) throw new Error(`API error ${res.status}`);
  return (await res.json()) as Me;
}

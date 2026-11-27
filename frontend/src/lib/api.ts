/** Server-side API base URL (Cloud Run service URL in hosted environments). */
export function apiBaseUrl(): string {
  return process.env.API_BASE_URL ?? "http://localhost:8000";
}

export type Readiness = {
  status: "ready" | "not_ready";
  checks: Record<string, string>;
};

export async function getReadiness(): Promise<Readiness | null> {
  try {
    const res = await fetch(`${apiBaseUrl()}/readyz`, { cache: "no-store" });
    return (await res.json()) as Readiness;
  } catch {
    return null;
  }
}

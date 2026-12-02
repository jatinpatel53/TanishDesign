// Public uptime check for an external monitor: 200 when the web app, the API and the database all
// answer, 503 otherwise. Unlike /healthz (web liveness only), this follows the path a customer's
// request takes. It reveals nothing beyond up or down.
import { apiBaseUrl } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function GET() {
  let up = false;
  try {
    const res = await fetch(`${apiBaseUrl()}/readyz`, { cache: "no-store", signal: AbortSignal.timeout(4000) });
    up = res.ok;
  } catch {
    up = false;
  }
  return Response.json({ status: up ? "up" : "down" }, { status: up ? 200 : 503, headers: { "Cache-Control": "no-store" } });
}

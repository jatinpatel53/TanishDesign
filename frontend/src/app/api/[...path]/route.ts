// Same-origin proxy: the browser calls /api/* on the web app, which forwards to the API service.
// On Cloud Run the web and API live on different *.run.app hosts (different sites), so session
// cookies only work if the browser never talks to the API host directly. Once a custom domain
// with a load balancer routes /api to the API service, this proxy can be removed.
import { apiBaseUrl } from "@/lib/api";

// Behind a Cloudflare Tunnel, /api/* should go straight to the API (operations/PERFORMANCE.md);
// this proxy stays as the fallback and for environments without that routing.
const FORWARD_REQUEST = ["cookie", "content-type", "x-csrf-token", "user-agent", "x-request-id", "idempotency-key", "x-razorpay-signature", "x-razorpay-event-id", "cf-connecting-ip"];
const DROP_RESPONSE = new Set(["content-encoding", "content-length", "transfer-encoding", "connection", "set-cookie"]);

async function proxy(req: Request, ctx: { params: Promise<{ path: string[] }> }): Promise<Response> {
  const { path } = await ctx.params;
  const src = new URL(req.url);
  const target = `${apiBaseUrl()}/api/${path.map(encodeURIComponent).join("/")}${src.search}`;

  const headers = new Headers();
  for (const name of FORWARD_REQUEST) {
    const v = req.headers.get(name);
    if (v) headers.set(name, v);
  }
  // Behind a Cloudflare Tunnel the edge's CF-Connecting-IP is the real visitor address.
  const fwd = req.headers.get("cf-connecting-ip") ?? req.headers.get("x-forwarded-for");
  if (fwd) headers.set("x-forwarded-for", fwd);

  const hasBody = !["GET", "HEAD"].includes(req.method);
  const upstream = await fetch(target, {
    method: req.method,
    headers,
    body: hasBody ? await req.arrayBuffer() : undefined,
    redirect: "manual",
    cache: "no-store",
  });

  const out = new Headers();
  upstream.headers.forEach((v, k) => {
    if (!DROP_RESPONSE.has(k)) out.set(k, v);
  });
  for (const c of upstream.headers.getSetCookie()) out.append("set-cookie", c);
  return new Response(upstream.status === 204 ? null : upstream.body, { status: upstream.status, headers: out });
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };

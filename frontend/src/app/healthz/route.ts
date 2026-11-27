// Liveness probe for Cloud Run; does not call the API.
export function GET() {
  return Response.json({ status: "ok" });
}

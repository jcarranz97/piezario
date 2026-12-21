import { apiBaseUrl } from "@/lib/api";
import { forward, isUuid, relay } from "@/lib/api-proxy";
import { getSessionToken } from "@/lib/session";

type Params = { params: Promise<{ id: string }> };

/**
 * A font or icon, inline, for @font-face and <img> (FR-106, FR-112).
 * The URL carries ?v=<hash>, so the browser may cache it for good.
 */
export async function GET(request: Request, { params }: Params) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  const token = await getSessionToken();
  if (!token) return new Response("Not found", { status: 404 });
  const inm = request.headers.get("if-none-match");
  const upstream = await fetch(`${apiBaseUrl()}/assets/${id}/content`, {
    headers: { Authorization: `Bearer ${token}`, ...(inm ? { "If-None-Match": inm } : {}) },
    cache: "no-store",
  });
  const response = relay(upstream);
  const query = new URL(request.url).searchParams;
  // Only a URL naming the content may be cached for good.
  if (response.ok && !query.has("v")) response.headers.set("cache-control", "private, no-cache");
  if (response.ok && query.has("download")) {
    const disposition = response.headers.get("content-disposition");
    if (disposition) response.headers.set("content-disposition", disposition.replace(/^inline/, "attachment"));
  }
  return response;
}

/** Remove a file added on the server. */
export async function DELETE(_request: Request, { params }: Params) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  return forward(`/assets/${id}`, { method: "DELETE" });
}

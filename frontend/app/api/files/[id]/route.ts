import { apiBaseUrl } from "@/lib/api";
import { browserUrl, isUuid, relay } from "@/lib/api-proxy";
import { getSessionToken } from "@/lib/session";
import type { DownloadLink } from "@/lib/types";

/**
 * A project file. Shown inline (images, text), it streams through here
 * with the session's token (FR-085). Downloaded, it redirects to a
 * short-lived signed link instead, so a large file is not relayed by
 * this server when the API has a public address (FR-168).
 */
export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  const token = await getSessionToken();
  if (!token) return new Response("Not found", { status: 404 });
  const auth = { Authorization: `Bearer ${token}` };

  if (new URL(request.url).searchParams.has("download")) {
    const res = await fetch(`${apiBaseUrl()}/files/${id}/link`, {
      method: "POST",
      headers: auth,
      cache: "no-store",
    });
    if (!res.ok) return new Response("Not found", { status: res.status === 404 ? 404 : 502 });
    const link = (await res.json()) as DownloadLink;
    // A relative Location: behind a proxy, request.url carries the
    // server's own bind address, not the one the browser used.
    return new Response(null, {
      status: 302,
      headers: { Location: browserUrl(link.url), "Cache-Control": "no-store" },
    });
  }

  const inm = request.headers.get("if-none-match");
  const upstream = await fetch(`${apiBaseUrl()}/files/${id}/content`, {
    headers: { ...auth, ...(inm ? { "If-None-Match": inm } : {}) },
    cache: "no-store",
  });
  return relay(upstream);
}

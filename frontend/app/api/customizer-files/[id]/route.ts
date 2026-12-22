import { apiBaseUrl } from "@/lib/api";
import { isUuid, relay } from "@/lib/api-proxy";
import { getSessionToken } from "@/lib/session";
import type { DownloadLink } from "@/lib/types";

/**
 * A generated file, for the preview and for downloading. Membership is
 * checked when the link is issued; the bytes then come from the API's
 * signed route, relayed here (generated files are small).
 */
export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  const token = await getSessionToken();
  if (!token) return new Response("Not found", { status: 404 });
  const res = await fetch(`${apiBaseUrl()}/customizer-files/${id}/link`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!res.ok) return new Response("Not found", { status: res.status === 404 ? 404 : 502 });
  const link = (await res.json()) as DownloadLink;
  const signed = link.url.split("/customizer-files/signed/")[1];
  if (!signed || !/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(signed)) {
    return new Response("Not found", { status: 404 });
  }
  return relay(await fetch(`${apiBaseUrl()}/customizer-files/signed/${signed}`, { cache: "no-store" }));
}

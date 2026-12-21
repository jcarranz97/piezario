import { browserUrl, forward, isUuid } from "@/lib/api-proxy";
import type { DownloadLink } from "@/lib/types";

/** A signed link to the project's zip, as a URL the browser can follow. */
export async function POST(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  const res = await forward(`/projects/${id}/archive/link`, { method: "POST" });
  if (!res.ok) return res;
  const link = (await res.json()) as DownloadLink;
  return Response.json({ ...link, url: browserUrl(link.url) });
}

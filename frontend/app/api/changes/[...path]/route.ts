import { browserUrl, forward, isUuid } from "@/lib/api-proxy";
import type { DownloadLink } from "@/lib/types";

/** What the history and release windows, the token card and the space card ask from the browser. */
const ALLOWED: { method: string; pattern: RegExp }[] = [
  { method: "PATCH", pattern: /^projects\/UUID\/changes\/\d{1,9}$/ },
  { method: "POST", pattern: /^projects\/UUID\/changes\/\d{1,9}\/restore$/ },
  { method: "POST", pattern: /^projects\/UUID\/changes\/\d{1,9}\/archive\/link$/ },
  { method: "GET", pattern: /^projects\/UUID\/changes\/\d{1,9}\/link$/ },
  { method: "GET", pattern: /^projects\/UUID\/release-preview$/ },
  { method: "POST", pattern: /^catalogs\/UUID\/(purge|release)$/ },
  { method: "POST", pattern: /^tokens$/ },
  { method: "DELETE", pattern: /^tokens\/UUID$/ },
];

async function handle(request: Request, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  const shape = path.map((s) => (isUuid(s) ? "UUID" : s)).join("/");
  if (!ALLOWED.some((a) => a.method === request.method && a.pattern.test(shape))) {
    return new Response("Not found", { status: 404 });
  }
  const target = `/${path.map(encodeURIComponent).join("/")}`;
  if (request.method === "GET" && shape.endsWith("/release-preview")) {
    return forward(`${target}${new URL(request.url).search}`, { method: "GET" });
  }
  // A file's link, followed at once: what an <a> can point at.
  if (request.method === "GET") {
    const file = new URL(request.url).searchParams.get("path") ?? "";
    const res = await forward(`${target}?path=${encodeURIComponent(file)}`, { method: "POST" });
    if (!res.ok) return new Response("Not found", { status: res.status === 410 ? 410 : 404 });
    const link = (await res.json()) as DownloadLink;
    return new Response(null, {
      status: 302,
      headers: { Location: browserUrl(link.url), "Cache-Control": "no-store" },
    });
  }
  const body = request.method === "DELETE" ? undefined : await request.text();
  const res = await forward(target, {
    method: request.method,
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body || undefined,
  });
  if (!res.ok || !shape.endsWith("/archive/link")) return res;
  const link = (await res.json()) as DownloadLink;
  return Response.json({ ...link, url: browserUrl(link.url) });
}

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
export const DELETE = handle;

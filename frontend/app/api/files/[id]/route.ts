import { getSessionToken } from "@/lib/session";
import { apiBaseUrl } from "@/lib/api";

/**
 * Streams a project file from the backend with the session's token, so
 * the browser never needs the API's address or the JWT (FR-085). The
 * backend's headers — type, disposition, the sandboxing CSP — pass
 * through unchanged.
 */
const PASS_THROUGH = [
  "content-type",
  "content-length",
  "content-disposition",
  "content-security-policy",
  "x-content-type-options",
  "cache-control",
  "etag",
];

export async function GET(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/i.test(id)) {
    return new Response("Not found", { status: 404 });
  }
  const token = await getSessionToken();
  if (!token) return new Response("Not found", { status: 404 });

  const download = new URL(request.url).searchParams.has("download");
  const upstream = await fetch(
    `${apiBaseUrl()}/files/${id}/content${download ? "?download=true" : ""}`,
    {
      headers: {
        Authorization: `Bearer ${token}`,
        ...(request.headers.get("if-none-match")
          ? { "If-None-Match": request.headers.get("if-none-match")! }
          : {}),
      },
      cache: "no-store",
    },
  );
  if (!upstream.ok || !upstream.body) {
    return new Response("Not found", { status: upstream.status === 404 ? 404 : 502 });
  }
  const headers = new Headers();
  for (const name of PASS_THROUGH) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  return new Response(upstream.body, { status: 200, headers });
}

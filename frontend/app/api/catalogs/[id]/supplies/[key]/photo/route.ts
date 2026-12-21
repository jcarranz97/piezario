import { apiBaseUrl } from "@/lib/api";
import { forward, isUuid, relay } from "@/lib/api-proxy";
import { getSessionToken } from "@/lib/session";

type Params = { params: Promise<{ id: string; key: string }> };

const KEY = /^[a-z0-9-]{1,120}$/;

async function target(params: Params["params"]): Promise<string | null> {
  const { id, key } = await params;
  if (!isUuid(id) || !KEY.test(key)) return null;
  return `/catalogs/${id}/supplies/${key}/photo`;
}

/** The photo, inline. Cached for good when the URL carries its hash. */
export async function GET(request: Request, { params }: Params) {
  const path = await target(params);
  const token = await getSessionToken();
  if (!path || !token) return new Response("Not found", { status: 404 });
  const upstream = await fetch(`${apiBaseUrl()}${path}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  const response = relay(upstream);
  if (!new URL(request.url).searchParams.has("v")) {
    response.headers.set("cache-control", "private, no-cache");
  }
  return response;
}

/** Attach or replace it; the body is the image (FR-123). */
export async function PUT(request: Request, { params }: Params) {
  const path = await target(params);
  if (!path) return new Response("Not found", { status: 404 });
  const body = await request.arrayBuffer();
  return forward(path, {
    method: "PUT",
    headers: { "content-type": "application/octet-stream" },
    body,
  });
}

import "server-only";

import { apiBaseUrl } from "./api";
import { getSessionToken } from "./session";

const UUID = /^[0-9a-f-]{36}$/i;

export function isUuid(value: string): boolean {
  return UUID.test(value);
}

/**
 * Forward one request to the backend with the session's token and hand
 * back its status and JSON body unchanged, so the browser sees the API's
 * own error codes. For the few calls a client component makes directly.
 */
export async function forward(
  path: string,
  init: { method: string; headers?: Record<string, string>; body?: BodyInit },
): Promise<Response> {
  const token = await getSessionToken();
  if (!token) {
    return Response.json(
      { success: false, error: { code: "INVALID_TOKEN", message: "Sign in again.", details: {} } },
      { status: 401 },
    );
  }
  const upstream = await fetch(`${apiBaseUrl()}${path}`, {
    method: init.method,
    headers: { Authorization: `Bearer ${token}`, ...init.headers },
    body: init.body,
    cache: "no-store",
  });
  if (upstream.status === 204) return new Response(null, { status: 204 });
  // As bytes: a camera's picture passes through here too.
  return new Response(await upstream.arrayBuffer(), {
    status: upstream.status,
    headers: { "content-type": upstream.headers.get("content-type") ?? "application/json" },
  });
}

/**
 * Where the browser should go for a signed link. Absolute when the API
 * has a public address (the bytes then skip this server); otherwise the
 * relative link is relayed by /api/signed/….
 */
export function browserUrl(url: string): string {
  if (/^https?:\/\//i.test(url)) return url;
  if (url.startsWith("/files/signed/")) return `/api/signed/files/${url.slice(14)}`;
  if (url.startsWith("/projects/archive/")) return `/api/signed/archive/${url.slice(18)}`;
  if (url.startsWith("/versions/signed/")) return `/api/signed/versions/${url.slice(17)}`;
  if (url.startsWith("/versions/archive/")) return `/api/signed/version-archive/${url.slice(18)}`;
  throw new Error(`Unexpected download link ${url}`);
}

/** Response headers worth handing on from a streamed backend reply. */
export const STREAM_HEADERS = [
  "content-type",
  "content-length",
  "content-disposition",
  "content-security-policy",
  "x-content-type-options",
  "cache-control",
  "etag",
  "referrer-policy",
];

/** Relay a backend stream to the browser with its own headers. */
export function relay(upstream: Response): Response {
  if (!upstream.ok || !upstream.body) {
    return new Response(upstream.status === 410 ? "This link has expired." : "Not found", {
      status: upstream.status === 410 ? 410 : upstream.status === 404 ? 404 : 502,
    });
  }
  const headers = new Headers();
  for (const name of STREAM_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  return new Response(upstream.body, { status: 200, headers });
}

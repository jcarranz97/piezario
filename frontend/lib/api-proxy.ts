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
  return new Response(await upstream.text(), {
    status: upstream.status,
    headers: { "content-type": upstream.headers.get("content-type") ?? "application/json" },
  });
}

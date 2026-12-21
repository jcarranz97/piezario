import { cookies } from "next/headers";

import { AUTH_COOKIE_NAME } from "@/lib/api";

/**
 * POST only, so a prefetch or a stray link cannot sign anyone out.
 * The redirect is relative: behind Traefik `request.url` carries the
 * container's own address, not the one the browser used.
 */
export async function POST() {
  (await cookies()).delete(AUTH_COOKIE_NAME);
  return new Response(null, { status: 303, headers: { Location: "/login" } });
}

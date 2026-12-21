import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";

import { AUTH_COOKIE_NAME, ApiError, apiGet } from "./api";
import type { Me } from "./types";

/** The raw session token from the httpOnly cookie, or null. */
export async function getSessionToken(): Promise<string | null> {
  return (await cookies()).get(AUTH_COOKIE_NAME)?.value ?? null;
}

/**
 * The signed-in user, or null. Cached per request, so the layout, the
 * locale resolver and the page share one `/auth/me` call.
 */
export const getCurrentUser = cache(async (): Promise<Me | null> => {
  const token = await getSessionToken();
  if (!token) return null;
  try {
    return await apiGet<Me>("/auth/me", token);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
      return null;
    }
    throw error;
  }
});

/** The user and token for a page that needs a session; else to /login. */
export async function requireSession(): Promise<{ user: Me; token: string }> {
  const [user, token] = await Promise.all([getCurrentUser(), getSessionToken()]);
  if (!user || !token) redirect("/login");
  return { user, token };
}

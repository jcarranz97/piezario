import { type NextRequest, NextResponse } from "next/server";

// Kept in sync with AUTH_COOKIE_NAME in lib/api.ts; the proxy must not
// import server-only modules.
const AUTH_COOKIE_NAME = "piez_token";

/**
 * Send anyone without a session cookie to /login. This is only a UX
 * redirect: every API call is authorized by the backend regardless.
 */
export default function proxy(request: NextRequest) {
  if (request.cookies.get(AUTH_COOKIE_NAME)?.value) return NextResponse.next();
  const login = new URL("/login", request.url);
  const path = request.nextUrl.pathname;
  if (path !== "/") login.searchParams.set("next", path);
  return NextResponse.redirect(login);
}

export const config = {
  // Everything except the login page, sign-out, Next's assets and files,
  // and the /api route handlers: those authenticate every call against
  // the backend themselves, and the proxy would buffer (and cap) the
  // upload chunks passing through them.
  matcher: ["/((?!login|logout|api/|_next/|favicon\\.ico|.*\\.[a-z0-9]+$).*)"],
};

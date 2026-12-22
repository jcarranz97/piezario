import { forward, isUuid } from "@/lib/api-proxy";

/**
 * The slicing calls the Lab and Admin → Slicers make from the browser,
 * forwarded with the session's token. Only these shapes pass; anything
 * else is a 404 rather than an open proxy onto the API.
 */
const ALLOWED: { method: string; pattern: RegExp }[] = [
  { method: "GET", pattern: /^slicers$/ },
  { method: "GET", pattern: /^catalogs\/UUID\/slicing\/(presets|choice|spools|process-settings)$/ },
  { method: "PUT", pattern: /^catalogs\/UUID\/slicing\/(choice|default)$/ },
  { method: "PUT", pattern: /^projects\/UUID\/slicing\/default$/ },
  { method: "GET", pattern: /^catalogs\/UUID\/lab\/(files|slices)$/ },
  { method: "GET", pattern: /^lab\/(source|slices)$/ },
  { method: "POST", pattern: /^slices$/ },
  { method: "GET", pattern: /^slices\/UUID$/ },
  { method: "POST", pattern: /^slices\/UUID\/(prints|comments|save)$/ },
  { method: "PATCH", pattern: /^slices\/UUID$/ },
  { method: "DELETE", pattern: /^slices\/UUID$/ },
  { method: "DELETE", pattern: /^slices\/UUID\/(prints\/latest|comments\/UUID)$/ },
  { method: "GET", pattern: /^admin\/slicers$/ },
  { method: "GET", pattern: /^admin\/slicers\/[a-z-]{1,30}\/releases$/ },
  { method: "POST", pattern: /^admin\/slicers$/ },
  { method: "POST", pattern: /^admin\/slicers\/UUID\/(activate|test)$/ },
  { method: "DELETE", pattern: /^admin\/slicers\/UUID$/ },
  { method: "GET", pattern: /^admin\/slices\/UUID$/ },
];

function allowed(method: string, segments: string[]): boolean {
  const shape = segments.map((s) => (isUuid(s) ? "UUID" : s)).join("/");
  return ALLOWED.some((a) => a.method === method && a.pattern.test(shape));
}

async function handle(request: Request, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  if (!allowed(request.method, path)) return new Response("Not found", { status: 404 });
  const search = new URL(request.url).search;
  const body = request.method === "POST" || request.method === "PUT" || request.method === "PATCH" ? await request.text() : undefined;
  return forward(`/${path.map(encodeURIComponent).join("/")}${search}`, {
    method: request.method,
    headers: body ? { "content-type": "application/json" } : undefined,
    body,
  });
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;

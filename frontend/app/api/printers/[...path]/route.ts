import { forward, isUuid } from "@/lib/api-proxy";

/** The calls the Printers tab makes, and no others. */
const ALLOWED: { method: string; pattern: RegExp }[] = [
  { method: "GET", pattern: /^catalogs\/UUID\/printers$/ },
  { method: "POST", pattern: /^catalogs\/UUID\/(printers|printer-scans)$/ },
  { method: "GET", pattern: /^printer-scans\/UUID$/ },
  { method: "PATCH", pattern: /^printers\/UUID$/ },
  { method: "DELETE", pattern: /^printers\/UUID$/ },
  { method: "POST", pattern: /^printers\/UUID\/(check|jobs|bed-clear)$/ },
  { method: "GET", pattern: /^printers\/UUID\/(history|camera|picture)$/ },
  { method: "GET", pattern: /^print-jobs\/UUID\/picture$/ },
  { method: "POST", pattern: /^print-jobs\/UUID\/(pause|resume|cancel|move)$/ },
];

async function handle(request: Request, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  const shape = path.map((s) => (isUuid(s) ? "UUID" : s)).join("/");
  if (!ALLOWED.some((a) => a.method === request.method && a.pattern.test(shape))) {
    return new Response("Not found", { status: 404 });
  }
  const body = request.method === "POST" || request.method === "PATCH" ? await request.text() : "";
  return forward(`/${path.map(encodeURIComponent).join("/")}`, {
    method: request.method,
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body || undefined,
  });
}

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
export const DELETE = handle;

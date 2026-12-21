import { forward, isUuid } from "@/lib/api-proxy";

/** Add one font, icon, README or LICENSE; the body is the file (FR-296). */
export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string; tree: string }> },
) {
  const { id, tree } = await params;
  if (!isUuid(id) || (tree !== "fonts" && tree !== "icons")) {
    return new Response("Not found", { status: 404 });
  }
  const incoming = new URL(request.url).searchParams;
  const query = new URLSearchParams({ path: incoming.get("path") ?? "" });
  if (incoming.get("replace") === "true") query.set("replace", "true");
  const body = await request.arrayBuffer();
  return forward(`/catalogs/${id}/assets/${tree}?${query}`, {
    method: "POST",
    headers: {
      "content-type": "application/octet-stream",
      "content-length": String(body.byteLength),
    },
    body,
  });
}

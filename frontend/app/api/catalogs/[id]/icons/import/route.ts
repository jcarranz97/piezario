import { forward, isUuid } from "@/lib/api-proxy";

/** Save an icon from the online library into a folder (FR-110). */
export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  return forward(`/catalogs/${id}/icons/import`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: await request.text(),
  });
}

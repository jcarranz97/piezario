import { forward, isUuid } from "@/lib/api-proxy";

/** A hosted catalog's catalog.yaml: imported once, compared after (FR-126). */
export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  return forward(`/catalogs/${id}/inventory/import`, {
    method: "POST",
    headers: { "content-type": "application/yaml" },
    body: await request.text(),
  });
}

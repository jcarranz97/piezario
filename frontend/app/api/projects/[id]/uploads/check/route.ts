import { forward, isUuid } from "@/lib/api-proxy";

/** Before sending: is each file new, already there, or a replacement? */
export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  return forward(`/projects/${id}/uploads/check`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: await request.text(),
  });
}

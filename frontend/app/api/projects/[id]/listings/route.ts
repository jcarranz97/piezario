import { forward, isUuid } from "@/lib/api-proxy";

/** Add a link to where a project is sold. */
export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  return forward(`/projects/${id}/listings`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: await request.text(),
  });
}

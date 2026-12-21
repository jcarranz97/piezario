import { forward, isUuid } from "@/lib/api-proxy";

/** Announce a file to upload into a project (or resume it). */
export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  return forward(`/projects/${id}/uploads`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: await request.text(),
  });
}

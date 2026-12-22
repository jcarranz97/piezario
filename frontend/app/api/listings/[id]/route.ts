import { forward, isUuid } from "@/lib/api-proxy";

/** Take a selling link away. */
export async function DELETE(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  return forward(`/listings/${id}`, { method: "DELETE" });
}

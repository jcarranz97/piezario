import { forward, isUuid } from "@/lib/api-proxy";

/** Start a run; the API validates every value (FR-273). */
export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isUuid(id)) return new Response("Not found", { status: 404 });
  return forward(`/projects/${id}/customizer/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}

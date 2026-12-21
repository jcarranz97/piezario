import { forward, isUuid } from "@/lib/api-proxy";

type Params = { params: Promise<{ id: string }> };

async function uploadId(params: Params["params"]): Promise<string | null> {
  const { id } = await params;
  return isUuid(id) ? id : null;
}

/** Where an upload stands. */
export async function GET(_request: Request, { params }: Params) {
  const id = await uploadId(params);
  if (!id) return new Response("Not found", { status: 404 });
  return forward(`/uploads/${id}`, { method: "GET" });
}

/** One chunk, at the offset the browser says. */
export async function PUT(request: Request, { params }: Params) {
  const id = await uploadId(params);
  if (!id) return new Response("Not found", { status: 404 });
  const offset = request.headers.get("upload-offset") ?? "";
  if (!/^\d+$/.test(offset)) return new Response("Bad offset", { status: 400 });
  const body = await request.arrayBuffer();
  return forward(`/uploads/${id}/content`, {
    method: "PUT",
    headers: {
      "content-type": "application/octet-stream",
      "upload-offset": offset,
      "content-length": String(body.byteLength),
    },
    body,
  });
}

/** Stop an unfinished upload. */
export async function DELETE(_request: Request, { params }: Params) {
  const id = await uploadId(params);
  if (!id) return new Response("Not found", { status: 404 });
  return forward(`/uploads/${id}`, { method: "DELETE" });
}

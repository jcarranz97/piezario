import { apiBaseUrl } from "@/lib/api";
import { isUuid, relay } from "@/lib/api-proxy";
import { getSessionToken } from "@/lib/session";

/** catalog.yaml carrying the web's inventory, to commit (FR-292). */
export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const token = await getSessionToken();
  if (!isUuid(id) || !token) return new Response("Not found", { status: 404 });
  const upstream = await fetch(`${apiBaseUrl()}/catalogs/${id}/inventory/catalog.yaml`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  return relay(upstream);
}

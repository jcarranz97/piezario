import { apiBaseUrl } from "@/lib/api";
import { relay } from "@/lib/api-proxy";

/** Follow a signed link when the API has no public address, as its siblings do. */
export async function GET(_request: Request, { params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  if (!/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(token)) {
    return new Response("Not found", { status: 404 });
  }
  return relay(await fetch(`${apiBaseUrl()}/versions/archive/${token}`, { cache: "no-store" }));
}

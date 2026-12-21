import { forward } from "@/lib/api-proxy";

/** Search the online icon library through the API, which holds the key (FR-109). */
export async function GET(request: Request) {
  const incoming = new URL(request.url).searchParams;
  const query = new URLSearchParams({
    term: (incoming.get("term") ?? "").slice(0, 100),
    start: String(Math.max(0, Number(incoming.get("start")) || 0)),
  });
  return forward(`/icons/search?${query}`, { method: "GET" });
}

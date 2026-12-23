/** The browser's calls about changes, tokens and space. */
export async function callChanges<T>(
  path: string,
  method: "GET" | "POST" | "PATCH" | "DELETE",
  codes: Record<string, string>,
  body?: object,
): Promise<T> {
  const r = await fetch(`/api/changes/${path}`, {
    method,
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (r.status === 204) return undefined as T;
  const reply = await r.json().catch(() => null);
  if (!r.ok) {
    const code = reply?.error?.code as string | undefined;
    throw new Error((code && codes[code]) || reply?.error?.message || `HTTP ${r.status}`);
  }
  return reply as T;
}

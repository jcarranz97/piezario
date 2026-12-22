/** A call to the printers' relay; an API error becomes its message. */
export class PrinterApiError extends Error {
  constructor(
    message: string,
    readonly details: Record<string, unknown> | null,
  ) {
    super(message);
  }
}

export async function callPrinters<T>(path: string, method = "GET", body?: object): Promise<T> {
  const r = await fetch(`/api/printers/${path}`, {
    method,
    cache: "no-store",
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const reply = await r.json().catch(() => null);
  if (!r.ok) {
    const first = reply?.error?.details?.errors?.[0]?.message;
    throw new PrinterApiError(first ?? reply?.error?.message ?? `HTTP ${r.status}`, reply?.error?.details ?? null);
  }
  return reply as T;
}

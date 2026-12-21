import "server-only";

/** Name of the httpOnly cookie that holds the session JWT (Phase 1). */
export const AUTH_COOKIE_NAME = "piez_token";

/** Base URL of the backend API (`.../api/v1`), reached from the server. */
export function apiBaseUrl(): string {
  return process.env.API_URL_INTERNAL ?? "http://localhost:8100/api/v1";
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

/** Parse a backend error envelope into an {@link ApiError}. */
export async function toApiError(res: Response): Promise<ApiError> {
  let body: {
    error?: { code?: string; message?: string; details?: Record<string, unknown> };
  } | null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  return new ApiError(
    res.status,
    body?.error?.code ?? `HTTP_${res.status}`,
    body?.error?.message ?? res.statusText,
    body?.error?.details ?? {},
  );
}

/** GET a JSON resource. `token` is optional until auth lands in Phase 1. */
export async function apiGet<T>(path: string, token?: string): Promise<T> {
  const res = await fetch(`${apiBaseUrl()}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    cache: "no-store",
  });
  if (!res.ok) throw await toApiError(res);
  return (await res.json()) as T;
}

import "server-only";

import { ApiError, apiBaseUrl, apiGet } from "./api";
import type { ApiToken, Comparison, VersionDetail, VersionPage } from "./types";

const at = (projectId: string) => `/projects/${encodeURIComponent(projectId)}/versions`;

/** A page of a project's history, the latest first. */
export function getVersions(token: string, projectId: string, limit: number, offset: number): Promise<VersionPage> {
  return apiGet<VersionPage>(`${at(projectId)}?limit=${limit}&offset=${offset}`, token);
}

/** One version, or null when there is none by that number. */
export async function getVersion(token: string, projectId: string, number: number): Promise<VersionDetail | null> {
  try {
    return await apiGet<VersionDetail>(`${at(projectId)}/${number}`, token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export function compareVersions(token: string, projectId: string, from: number, to: number): Promise<Comparison> {
  return apiGet<Comparison>(`${at(projectId)}/${from}/compare?to=${to}`, token);
}

/** Longest text shown in the page. */
const TEXT_BYTES = 512 * 1024;

/** A text file as a version had it; null when it is gone or too long. */
export async function getVersionText(
  token: string,
  projectId: string,
  number: number,
  path: string,
): Promise<string | null> {
  const res = await fetch(`${apiBaseUrl()}${at(projectId)}/${number}/content?path=${encodeURIComponent(path)}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!res.ok || Number(res.headers.get("content-length") ?? 0) > TEXT_BYTES) {
    await res.body?.cancel();
    return null;
  }
  return res.text();
}

export function getTokens(token: string): Promise<ApiToken[]> {
  return apiGet<ApiToken[]>("/tokens", token);
}

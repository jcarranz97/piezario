import "server-only";

import { ApiError, apiBaseUrl, apiGet } from "./api";
import type { ApiToken, ChangeDetail, ChangePage, Comparison, Release } from "./types";

const at = (projectId: string) => `/projects/${encodeURIComponent(projectId)}/changes`;

/** A page of a project's history, the latest first. */
export function getChanges(token: string, projectId: string, limit: number, offset: number): Promise<ChangePage> {
  return apiGet<ChangePage>(`${at(projectId)}?limit=${limit}&offset=${offset}`, token);
}

/** One change, or null when there is none by that number. */
export async function getChange(token: string, projectId: string, number: number): Promise<ChangeDetail | null> {
  try {
    return await apiGet<ChangeDetail>(`${at(projectId)}/${number}`, token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export function compareChanges(token: string, projectId: string, from: number, to: number): Promise<Comparison> {
  return apiGet<Comparison>(`${at(projectId)}/${from}/compare?to=${to}`, token);
}

/** A project's releases, the latest first. */
export function getReleases(token: string, projectId: string): Promise<Release[]> {
  return apiGet<Release[]>(`/projects/${encodeURIComponent(projectId)}/releases`, token);
}

/** Longest text shown in the page. */
const TEXT_BYTES = 512 * 1024;

/** A text file as a change had it; null when it is gone or too long. */
export async function getChangeText(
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

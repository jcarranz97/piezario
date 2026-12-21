import "server-only";

import { apiGet } from "./api";

export type Health = { status: string; database: string };
export type Version = { name: string; version: string; git_sha: string };

export type BackendStatus =
  | { reachable: true; health: Health; version: Version }
  | { reachable: false };

/** Probe the backend. Never throws: the page renders either way. */
export async function getBackendStatus(): Promise<BackendStatus> {
  try {
    const [health, version] = await Promise.all([
      apiGet<Health>("/health"),
      apiGet<Version>("/version"),
    ]);
    return { reachable: true, health, version };
  } catch {
    return { reachable: false };
  }
}

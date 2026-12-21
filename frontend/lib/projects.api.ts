import "server-only";

import { ApiError, apiGet } from "./api";
import type { ProjectLookup, ProjectPage } from "./types";

export type ProjectFilters = {
  search?: string;
  category?: string;
  tag?: string;
  capabilities?: string[];
  limit?: number;
  offset?: number;
};

export function listProjects(
  token: string,
  catalogId: string,
  filters: ProjectFilters,
): Promise<ProjectPage> {
  const query = new URLSearchParams();
  if (filters.search) query.set("search", filters.search);
  if (filters.category) query.set("category", filters.category);
  if (filters.tag) query.set("tag", filters.tag);
  for (const c of filters.capabilities ?? []) query.append("capability", c);
  query.set("limit", String(filters.limit ?? 48));
  query.set("offset", String(filters.offset ?? 0));
  return apiGet<ProjectPage>(`/catalogs/${catalogId}/projects?${query}`, token);
}

/** A project by path; null when there is none (or never was). */
export async function lookupProject(
  token: string,
  catalogId: string,
  path: string,
): Promise<ProjectLookup | null> {
  try {
    return await apiGet<ProjectLookup>(
      `/catalogs/${catalogId}/projects/by-path?path=${encodeURIComponent(path)}`,
      token,
    );
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

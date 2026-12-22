import "server-only";

import { ApiError, apiGet } from "./api";
import type { ProjectDetail, ProjectLookup, ProjectPage, Readme } from "./types";

export type ProjectFilters = {
  search?: string;
  category?: string;
  tag?: string;
  /** A shop's name, or "*" for sold anywhere. */
  place?: string;
  capabilities?: string[];
  /** Also those put away. */
  archived?: boolean;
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
  if (filters.place) query.set("place", filters.place);
  if (filters.archived) query.set("archived", "true");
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

/** One project by id, or null when it is gone or not the caller's. */
export async function getProject(token: string, id: string): Promise<ProjectDetail | null> {
  try {
    return await apiGet<ProjectDetail>(`/projects/${encodeURIComponent(id)}`, token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

/** The README in the editor's three parts. */
export function getReadme(token: string, id: string): Promise<Readme> {
  return apiGet<Readme>(`/projects/${encodeURIComponent(id)}/readme`, token);
}

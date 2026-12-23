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
  /** Also those nobody released. */
  unreleased?: boolean;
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
  if (filters.unreleased) query.set("unreleased", "true");
  for (const c of filters.capabilities ?? []) query.append("capability", c);
  query.set("limit", String(filters.limit ?? 48));
  query.set("offset", String(filters.offset ?? 0));
  return apiGet<ProjectPage>(`/catalogs/${catalogId}/projects?${query}`, token);
}

/**
 * A project by path; null when there is none (or never was). What
 * everybody uses, or the change or release asked for.
 */
export async function lookupProject(
  token: string,
  catalogId: string,
  path: string,
  at: { change?: number; release?: number } = {},
): Promise<ProjectLookup | null> {
  const query = new URLSearchParams({ path });
  if (at.change) query.set("change", String(at.change));
  if (at.release) query.set("release", String(at.release));
  try {
    return await apiGet<ProjectLookup>(`/catalogs/${catalogId}/projects/by-path?${query}`, token);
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

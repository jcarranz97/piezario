import "server-only";

import { ApiError, apiGet } from "./api";
import type { AuditEntry, Catalog, Member } from "./types";

export function listCatalogs(token: string): Promise<Catalog[]> {
  return apiGet<Catalog[]>("/catalogs", token);
}

/** The catalog at `/{slug}`, or null for missing **or** not a member. */
export async function getCatalogBySlug(
  token: string,
  slug: string,
): Promise<Catalog | null> {
  try {
    return await apiGet<Catalog>(
      `/catalogs/by-slug/${encodeURIComponent(slug)}`,
      token,
    );
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export function listMembers(token: string, catalogId: string): Promise<Member[]> {
  return apiGet<Member[]>(`/catalogs/${catalogId}/members`, token);
}

export function recentActivity(
  token: string,
  catalogId: string,
): Promise<AuditEntry[]> {
  return apiGet<AuditEntry[]>(`/catalogs/${catalogId}/audit?limit=20`, token);
}

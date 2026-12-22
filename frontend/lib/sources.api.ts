import "server-only";

import { apiGet } from "./api";
import type { CatalogImport, Source, SyncReview } from "./types";

export function getSource(token: string, catalogId: string): Promise<Source | null> {
  return apiGet<Source | null>(`/catalogs/${catalogId}/source`, token);
}

/** How a hosted catalog was filled from a repository, or null. */
export function getImport(token: string, catalogId: string): Promise<CatalogImport | null> {
  return apiGet<CatalogImport | null>(`/catalogs/${catalogId}/import`, token);
}

export function getSyncReview(token: string, catalogId: string): Promise<SyncReview> {
  return apiGet<SyncReview>(`/catalogs/${catalogId}/sync-review`, token);
}

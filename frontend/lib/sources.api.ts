import "server-only";

import { apiGet } from "./api";
import type { Source, SyncReview } from "./types";

export function getSource(token: string, catalogId: string): Promise<Source | null> {
  return apiGet<Source | null>(`/catalogs/${catalogId}/source`, token);
}

export function getSyncReview(token: string, catalogId: string): Promise<SyncReview> {
  return apiGet<SyncReview>(`/catalogs/${catalogId}/sync-review`, token);
}

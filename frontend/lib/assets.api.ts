import "server-only";

import { apiGet } from "./api";
import type { FontList, IconList } from "./types";

export function listFonts(token: string, catalogId: string): Promise<FontList> {
  return apiGet<FontList>(`/catalogs/${catalogId}/fonts`, token);
}

export function listIcons(token: string, catalogId: string): Promise<IconList> {
  return apiGet<IconList>(`/catalogs/${catalogId}/icons`, token);
}

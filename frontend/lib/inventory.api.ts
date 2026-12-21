import "server-only";

import { apiGet } from "./api";
import type { CostSettings, Filament, InventoryReview, Supply } from "./types";

export function getCostSettings(token: string, catalogId: string): Promise<CostSettings> {
  return apiGet<CostSettings>(`/catalogs/${catalogId}/cost-settings`, token);
}

export function listFilaments(token: string, catalogId: string): Promise<Filament[]> {
  return apiGet<Filament[]>(`/catalogs/${catalogId}/filaments`, token);
}

export function listSupplies(token: string, catalogId: string): Promise<Supply[]> {
  return apiGet<Supply[]>(`/catalogs/${catalogId}/supplies`, token);
}

export function getSupply(token: string, catalogId: string, key: string): Promise<Supply> {
  return apiGet<Supply>(`/catalogs/${catalogId}/supplies/${encodeURIComponent(key)}`, token);
}

export function getInventoryReview(token: string, catalogId: string): Promise<InventoryReview> {
  return apiGet<InventoryReview>(`/catalogs/${catalogId}/inventory/differences`, token);
}

import "server-only";

import { apiGet } from "./api";
import type { CostCard, PricingDifference, SupplyUse } from "./types";

/** The project's cost card, or null when there is nothing to price (FR-144). */
export async function getCostCard(
  token: string,
  projectId: string,
  filamentKey?: string | null,
): Promise<CostCard | null> {
  const query = filamentKey ? `?filament_key=${encodeURIComponent(filamentKey)}` : "";
  const card = await apiGet<CostCard | undefined>(`/projects/${projectId}/cost${query}`, token);
  return card ?? null;
}

export function getSupplyUses(token: string, catalogId: string, key: string): Promise<SupplyUse[]> {
  return apiGet<SupplyUse[]>(`/catalogs/${catalogId}/supplies/${encodeURIComponent(key)}/uses`, token);
}

export function getPricingDifferences(token: string, catalogId: string): Promise<PricingDifference[]> {
  return apiGet<PricingDifference[]>(`/catalogs/${catalogId}/pricing-differences`, token);
}

"use server";

import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { api } from "@/lib/api";
import { failure } from "@/lib/errors";
import { getSessionToken } from "@/lib/session";
import type { CostCard } from "@/lib/types";

export type PricingBody = {
  markup_percent?: string | null;
  discount_percent?: string | null;
  target_price?: string;
  group?: string;
  reset?: boolean;
  /** The filament the card shows; the target is solved at its price. */
  filament_key?: string;
};

export type PricingState = ActionState & { card?: CostCard | null };

/**
 * Set a project's markup or discount, or a target price (FR-141, FR-142).
 *
 * The API answers with the repriced card, which the card renders as is.
 * Nothing is revalidated: every page here is dynamic, and re-rendering
 * the whole project page inside the action left the card's transition
 * pending now and then.
 */
export async function setPricingAction(projectId: string, body: PricingBody): Promise<PricingState> {
  const { dict } = await getServerI18n();
  try {
    const card = await api<CostCard | undefined>(`/projects/${projectId}/pricing`, {
      method: "PUT",
      token: await getSessionToken(),
      json: body,
    });
    return { ok: true, error: null, stamp: Date.now(), card: card ?? null };
  } catch (error) {
    return failure(error, dict);
  }
}

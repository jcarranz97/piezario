"use server";

import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { ApiError, api } from "@/lib/api";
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
  /** Yes to a kit priced above the sum of its parts (FR-142). */
  confirm?: boolean;
};

/** What a kit priced above its parts would earn, waiting for a yes. */
export type PricingConfirm = { price: string; extra_profit: string | null; markup_percent: string | null };

export type PricingState = ActionState & { card?: CostCard | null; confirm?: PricingConfirm };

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
    if (error instanceof ApiError && error.code === "PRICE_ABOVE_PARTS_NEEDS_CONFIRM") {
      return { ok: false, error: null, confirm: error.details as PricingConfirm };
    }
    return failure(error, dict);
  }
}

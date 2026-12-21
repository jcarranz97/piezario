import "server-only";

import type { Dictionary } from "@/i18n/dictionaries/en";

import type { ActionState } from "./action-state";
import { ApiError } from "./api";

export type { ActionState };

/** Turn any thrown value into a localized ActionState. */
export function failure(error: unknown, dict: Dictionary): ActionState {
  if (error instanceof ApiError) {
    const fields: Record<string, string> = {};
    const raw = error.details?.errors;
    if (Array.isArray(raw)) {
      for (const item of raw as { field?: string; message?: string }[]) {
        if (item.field && item.message) {
          fields[item.field] = dict.errors.fields[item.field] ?? item.message;
        }
      }
    }
    return {
      ok: false,
      stamp: Date.now(),
      error: dict.errors.codes[error.code] ?? error.message ?? dict.errors.generic,
      fields,
    };
  }
  if (error instanceof TypeError) {
    return { ok: false, error: dict.errors.unreachable };
  }
  return { ok: false, error: dict.errors.generic };
}

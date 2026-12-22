"use server";

import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { api } from "@/lib/api";
import { failure } from "@/lib/errors";
import { getSessionToken } from "@/lib/session";
import type { CustomizerForm } from "@/lib/types";

/** Save these values as where the form starts, or forget them (null). */
export async function saveCustomizerDefaultsAction(
  projectId: string,
  params: Record<string, unknown> | null,
): Promise<ActionState & { form?: CustomizerForm }> {
  const { dict } = await getServerI18n();
  try {
    const form = await api<CustomizerForm>(`/projects/${projectId}/customizer/defaults`, {
      method: params ? "PUT" : "DELETE",
      token: await getSessionToken(),
      ...(params ? { json: { params } } : {}),
    });
    return { ok: true, error: null, stamp: Date.now(), form };
  } catch (error) {
    return failure(error, dict);
  }
}

/** Switch a project's customizer on or off (FR-280). */
export async function setCustomizerEnabledAction(
  projectId: string,
  enabled: boolean,
): Promise<ActionState & { form?: CustomizerForm }> {
  const { dict } = await getServerI18n();
  try {
    const form = await api<CustomizerForm>(`/projects/${projectId}/customizer`, {
      method: "PATCH",
      token: await getSessionToken(),
      json: { enabled },
    });
    return { ok: true, error: null, stamp: Date.now(), form };
  } catch (error) {
    return failure(error, dict);
  }
}

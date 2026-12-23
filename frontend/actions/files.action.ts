"use server";

import { revalidatePath } from "next/cache";

import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { api } from "@/lib/api";
import { failure } from "@/lib/errors";
import { getSessionToken } from "@/lib/session";

/** Remove an uploaded file from its project; the change that leaves it out. */
export async function deleteFileAction(fileId: string): Promise<ActionState & { change?: number | null }> {
  const { dict } = await getServerI18n();
  let change: number | null;
  try {
    ({ change } = await api<{ change: number | null }>(`/files/${encodeURIComponent(fileId)}`, {
      method: "DELETE",
      token: await getSessionToken(),
    }));
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath("/", "layout");
  return { ok: true, error: null, stamp: Date.now(), change };
}

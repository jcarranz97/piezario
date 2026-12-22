"use server";

import { revalidatePath } from "next/cache";

import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { api } from "@/lib/api";
import { failure } from "@/lib/errors";
import { importFrom } from "@/lib/import-form";
import { getSessionToken } from "@/lib/session";
import type { Source } from "@/lib/types";

const done = (): ActionState => ({ ok: true, error: null, stamp: Date.now() });

/** Link or update the repository. The backend checks it with GitHub first. */
export async function saveSourceAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  const slug = String(form.get("slug"));
  const pasted = String(form.get("token") ?? "").trim();
  const interval = String(form.get("sync_interval") ?? "manual");
  // Omitted keeps the stored token; "" removes it; anything else replaces it.
  let token: string | null = null;
  if (pasted) token = pasted;
  else if (form.get("remove_token") === "on") token = "";
  try {
    await api<Source>(`/catalogs/${form.get("catalog_id")}/source`, {
      method: "PUT",
      token: await getSessionToken(),
      json: {
        repo_url: String(form.get("repo_url") ?? ""),
        branch: String(form.get("branch") ?? "").trim() || "main",
        subdirectory: String(form.get("subdirectory") ?? "").trim() || null,
        token,
        token_expires_at: String(form.get("token_expires_at") ?? "") || null,
        sync_interval_minutes: interval === "manual" ? null : Number(interval),
      },
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  return done();
}

/** Copy a repository into an empty hosted catalog, or try again. */
export async function importRepoAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  if (!form.has("parts")) {
    return { ok: false, error: dict.imports.partsNone, stamp: Date.now() };
  }
  try {
    await api(`/catalogs/${form.get("catalog_id")}/import`, {
      method: "POST",
      token: await getSessionToken(),
      json: importFrom(form),
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${form.get("slug")}`, "layout");
  return done();
}

export async function syncNowAction(catalogId: string, slug: string): Promise<ActionState> {
  const { dict } = await getServerI18n();
  try {
    await api(`/catalogs/${catalogId}/sync`, {
      method: "POST",
      token: await getSessionToken(),
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  return done();
}

export async function resolveMoveAction(
  changeId: string,
  slug: string,
  decision: "confirm" | "reject",
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  try {
    await api(`/sync-changes/${changeId}/${decision}-move`, {
      method: "POST",
      token: await getSessionToken(),
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  return done();
}

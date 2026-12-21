"use server";

import { revalidatePath } from "next/cache";

import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { api } from "@/lib/api";
import { failure } from "@/lib/errors";
import { getSessionToken } from "@/lib/session";

/**
 * The inventory's writes (FR-113 to FR-131, FR-291). Each takes plain
 * values rather than FormData, since the forms hold lists (colors,
 * per-material rates) that a flat form cannot carry.
 */

type Method = "POST" | "PUT" | "PATCH" | "DELETE";

async function call(slug: string, method: Method, path: string, json?: unknown): Promise<ActionState> {
  const { dict } = await getServerI18n();
  let data: Record<string, string> | undefined;
  try {
    const body = await api<{ key?: string } | undefined>(path, {
      method,
      token: await getSessionToken(),
      json,
    });
    if (body?.key) data = { key: body.key };
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  return { ok: true, error: null, stamp: Date.now(), data };
}

const seg = encodeURIComponent;

export async function saveCostSettingsAction(catalogId: string, slug: string, body: unknown) {
  return call(slug, "PUT", `/catalogs/${catalogId}/cost-settings`, body);
}

export async function saveFilamentAction(catalogId: string, slug: string, key: string | null, body: unknown) {
  return key
    ? call(slug, "PATCH", `/catalogs/${catalogId}/filaments/${seg(key)}`, body)
    : call(slug, "POST", `/catalogs/${catalogId}/filaments`, body);
}

export async function deleteFilamentAction(catalogId: string, slug: string, key: string) {
  return call(slug, "DELETE", `/catalogs/${catalogId}/filaments/${seg(key)}`);
}

export async function saveSupplyAction(catalogId: string, slug: string, key: string | null, body: unknown) {
  return key
    ? call(slug, "PATCH", `/catalogs/${catalogId}/supplies/${seg(key)}`, body)
    : call(slug, "POST", `/catalogs/${catalogId}/supplies`, body);
}

export async function deleteSupplyAction(catalogId: string, slug: string, key: string) {
  return call(slug, "DELETE", `/catalogs/${catalogId}/supplies/${seg(key)}`);
}

export async function removeSupplyPhotoAction(catalogId: string, slug: string, key: string) {
  return call(slug, "DELETE", `/catalogs/${catalogId}/supplies/${seg(key)}/photo`);
}

export async function savePurchaseAction(
  catalogId: string,
  slug: string,
  supplyKey: string,
  purchaseId: string | null,
  body: unknown,
) {
  return purchaseId
    ? call(slug, "PATCH", `/purchases/${purchaseId}`, body)
    : call(slug, "POST", `/catalogs/${catalogId}/supplies/${seg(supplyKey)}/purchases`, body);
}

export async function deletePurchaseAction(slug: string, purchaseId: string) {
  return call(slug, "DELETE", `/purchases/${purchaseId}`);
}

export async function resolveDiffAction(slug: string, diffId: string, choice: "take-file" | "keep-web") {
  return call(slug, "POST", `/inventory-diffs/${diffId}/${choice}`);
}

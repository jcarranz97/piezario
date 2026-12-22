"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { api } from "@/lib/api";
import { failure } from "@/lib/errors";
import { importFrom } from "@/lib/import-form";
import { getSessionToken } from "@/lib/session";
import type { Catalog, Member, MemberCandidate, MemberRole } from "@/lib/types";

function lines(value: FormDataEntryValue | null): string[] {
  return String(value ?? "")
    .split(/[\n,]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export async function createCatalogAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  const source = String(form.get("source_type") ?? "github");
  if (source === "copy" && !form.has("parts")) {
    return { ok: false, error: dict.imports.partsNone, stamp: Date.now() };
  }
  let catalog: Catalog;
  try {
    catalog = await api<Catalog>("/catalogs", {
      method: "POST",
      token: await getSessionToken(),
      json: {
        name: String(form.get("name") ?? ""),
        slug: String(form.get("slug") ?? ""),
        description: String(form.get("description") ?? "") || null,
        // "copy" is a hosted catalog that starts from a repository.
        source_type: source === "copy" ? "hosted" : source,
        import_from: source === "copy" ? importFrom(form) : null,
      },
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath("/catalogs");
  redirect(`/${catalog.slug}`);
}

export async function updateCatalogAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  const slug = String(form.get("slug"));
  try {
    await api<Catalog>(`/catalogs/${form.get("catalog_id")}`, {
      method: "PATCH",
      token: await getSessionToken(),
      json: {
        name: String(form.get("name") ?? ""),
        description: String(form.get("description") ?? ""),
        exclude: lines(form.get("exclude")),
        output_dirs: lines(form.get("output_dirs")),
      },
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  return { ok: true, error: null, stamp: Date.now() };
}

export async function deleteCatalogAction(catalogId: string): Promise<ActionState> {
  const { dict } = await getServerI18n();
  try {
    await api(`/catalogs/${catalogId}`, {
      method: "DELETE",
      token: await getSessionToken(),
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath("/catalogs");
  redirect("/catalogs");
}

export async function addMemberAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  try {
    await api<Member>(`/catalogs/${form.get("catalog_id")}/members`, {
      method: "POST",
      token: await getSessionToken(),
      json: {
        username: String(form.get("username") ?? ""),
        role: String(form.get("role") ?? "editor"),
      },
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${form.get("slug")}`, "layout");
  return { ok: true, error: null, stamp: Date.now() };
}

/** Users an owner could add, for the add-member field. Never throws. */
export async function searchMemberCandidatesAction(
  catalogId: string,
  query: string,
): Promise<MemberCandidate[]> {
  if (!query.trim()) return [];
  try {
    return await api<MemberCandidate[]>(
      `/catalogs/${catalogId}/member-candidates?q=${encodeURIComponent(query)}`,
      { token: await getSessionToken() },
    );
  } catch {
    return [];
  }
}

export async function changeMemberRoleAction(
  catalogId: string,
  slug: string,
  userId: string,
  role: MemberRole,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  try {
    await api<Member>(`/catalogs/${catalogId}/members/${userId}`, {
      method: "PATCH",
      token: await getSessionToken(),
      json: { role },
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  return { ok: true, error: null, stamp: Date.now() };
}

export async function removeMemberAction(
  catalogId: string,
  slug: string,
  userId: string,
  isSelf: boolean,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  try {
    await api(`/catalogs/${catalogId}/members/${userId}`, {
      method: "DELETE",
      token: await getSessionToken(),
    });
  } catch (error) {
    return failure(error, dict);
  }
  if (isSelf) {
    revalidatePath("/catalogs");
    redirect("/catalogs");
  }
  revalidatePath(`/${slug}`, "layout");
  return { ok: true, error: null, stamp: Date.now() };
}

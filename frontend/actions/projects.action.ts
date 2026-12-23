"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { api } from "@/lib/api";
import { failure } from "@/lib/errors";
import { getSessionToken } from "@/lib/session";
import type { ProjectDetail } from "@/lib/types";
import { projectUrl } from "@/lib/urls";

const text = (form: FormData, key: string) => String(form.get(key) ?? "").trim();

/** "PLA, PETG" → ["PLA", "PETG"]. */
const list = (form: FormData, key: string) =>
  text(form, key)
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean);

/** A project the server owns (FR-293). Goes to its page. */
export async function createProjectAction(_prev: ActionState, form: FormData): Promise<ActionState> {
  const { dict } = await getServerI18n();
  const slug = text(form, "slug");
  let project: ProjectDetail;
  try {
    project = await api<ProjectDetail>(`/catalogs/${text(form, "catalog_id")}/projects`, {
      method: "POST",
      token: await getSessionToken(),
      json: { path: text(form, "path"), title: text(form, "title") || null },
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`);
  redirect(projectUrl(slug, project.path));
}

/** Write the README from the editor. Goes back to the project. */
export async function saveReadmeAction(_prev: ActionState, form: FormData): Promise<ActionState> {
  const { dict } = await getServerI18n();
  const slug = text(form, "slug");
  let project: ProjectDetail;
  try {
    project = await api<ProjectDetail>(`/projects/${text(form, "project_id")}/readme`, {
      method: "PUT",
      token: await getSessionToken(),
      json: {
        fields: {
          title: text(form, "title") || null,
          description: text(form, "description") || null,
          status: text(form, "status") || null,
          source: text(form, "source") || null,
          license: text(form, "license") || null,
          date: text(form, "date") || null,
          tags: list(form, "tags"),
          materials: list(form, "materials"),
          printers: list(form, "printers"),
          profiles: list(form, "profiles"),
        },
        other_yaml: String(form.get("other_yaml") ?? ""),
        body: String(form.get("body") ?? ""),
        version: Number(text(form, "version")) || null,
      },
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  redirect(projectUrl(slug, project.path));
}

/** Rename or move. The old address keeps working (FR-062). */
export async function moveProjectAction(_prev: ActionState, form: FormData): Promise<ActionState> {
  const { dict } = await getServerI18n();
  const slug = text(form, "slug");
  let project: ProjectDetail;
  try {
    project = await api<ProjectDetail>(`/projects/${text(form, "project_id")}`, {
      method: "PATCH",
      token: await getSessionToken(),
      json: { path: text(form, "path") },
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  redirect(projectUrl(slug, project.path));
}

/** Put a project away, or bring it back. Goes to its page (FR-325). */
export async function archiveProjectAction(
  projectId: string,
  slug: string,
  archived: boolean,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  let project: ProjectDetail;
  try {
    project = await api<ProjectDetail>(`/projects/${encodeURIComponent(projectId)}/archived`, {
      method: "PUT",
      token: await getSessionToken(),
      json: { archived },
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  redirect(projectUrl(slug, project.path));
}

/** Remove a project the server owns. Goes back to the grid. */
export async function deleteProjectAction(projectId: string, slug: string): Promise<ActionState> {
  const { dict } = await getServerI18n();
  try {
    await api<void>(`/projects/${encodeURIComponent(projectId)}`, {
      method: "DELETE",
      token: await getSessionToken(),
    });
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath(`/${slug}`, "layout");
  redirect(`/${slug}`);
}

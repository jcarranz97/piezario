"use server";

import { revalidatePath } from "next/cache";

import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { api } from "@/lib/api";
import { failure } from "@/lib/errors";
import { getSessionToken } from "@/lib/session";
import type { User } from "@/lib/types";

async function run(
  call: (token: string | null) => Promise<unknown>,
  data?: Record<string, string>,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  try {
    await call(await getSessionToken());
  } catch (error) {
    return failure(error, dict);
  }
  revalidatePath("/admin/users");
  return { ok: true, error: null, data, stamp: Date.now() };
}

export async function createUserAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const username = String(form.get("username") ?? "").trim();
  return run(
    (token) =>
      api<User>("/users", {
        method: "POST",
        token,
        json: {
          username,
          email: String(form.get("email") ?? ""),
          password: String(form.get("password") ?? ""),
          display_name: String(form.get("display_name") ?? "") || null,
          role: String(form.get("role") ?? "user"),
        },
      }),
    { username },
  );
}

export async function resetPasswordAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const id = String(form.get("user_id"));
  return run((token) =>
    api(`/users/${id}/password`, {
      method: "POST",
      token,
      json: { new_password: String(form.get("new_password") ?? "") },
    }),
  );
}

export async function setRoleAction(
  userId: string,
  role: "user" | "admin",
): Promise<ActionState> {
  return run((token) =>
    api(`/users/${userId}/role`, { method: "PUT", token, json: { role } }),
  );
}

export async function setActiveAction(
  userId: string,
  active: boolean,
): Promise<ActionState> {
  return run((token) =>
    api(`/users/${userId}/${active ? "activate" : "deactivate"}`, {
      method: "POST",
      token,
    }),
  );
}

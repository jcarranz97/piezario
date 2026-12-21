"use server";

import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";

import { LOCALE_COOKIE } from "@/i18n/config";
import { getServerI18n } from "@/i18n/server";
import type { ActionState } from "@/lib/action-state";
import { AUTH_COOKIE_NAME, api } from "@/lib/api";
import { failure } from "@/lib/errors";
import { getSessionToken } from "@/lib/session";
import type { Me } from "@/lib/types";

const SEVEN_DAYS = 60 * 60 * 24 * 7;

/** Only same-site paths, so `?next=` cannot send anyone elsewhere. */
function safeNext(value: FormDataEntryValue | null): string {
  const next = typeof value === "string" ? value : "";
  return next.startsWith("/") && !next.startsWith("//") ? next : "/";
}

export async function loginAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  const forwarded = (await headers()).get("x-forwarded-for");
  let token: string;
  try {
    const res = await api<{ access_token: string }>("/auth/login", {
      method: "POST",
      form: {
        username: String(form.get("login") ?? ""),
        password: String(form.get("password") ?? ""),
      },
      // The rate limit is per client address, not per frontend pod.
      headers: forwarded ? { "X-Forwarded-For": forwarded } : undefined,
    });
    token = res.access_token;
  } catch (error) {
    return failure(error, dict);
  }

  (await cookies()).set(AUTH_COOKIE_NAME, token, {
    httpOnly: true,
    sameSite: "lax",
    // Plain HTTP on the LAN: a Secure cookie would never be sent back.
    secure: process.env.COOKIE_SECURE === "true",
    path: "/",
    maxAge: SEVEN_DAYS,
  });
  redirect(safeNext(form.get("next")));
}

export async function changePasswordAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  const next = String(form.get("new_password") ?? "");
  if (next !== String(form.get("confirm_password") ?? "")) {
    return { ok: false, error: dict.account.mismatch, stamp: Date.now() };
  }
  try {
    await api("/auth/me/password", {
      method: "PUT",
      token: await getSessionToken(),
      json: {
        current_password: String(form.get("current_password") ?? ""),
        new_password: next,
      },
    });
    return { ok: true, error: null, stamp: Date.now() };
  } catch (error) {
    return failure(error, dict);
  }
}

export async function updateProfileAction(
  _prev: ActionState,
  form: FormData,
): Promise<ActionState> {
  const { dict } = await getServerI18n();
  const locale = String(form.get("preferred_locale") ?? "es");
  try {
    await api<Me>("/users/me", {
      method: "PUT",
      token: await getSessionToken(),
      json: {
        display_name: String(form.get("display_name") ?? ""),
        preferred_locale: locale,
      },
    });
  } catch (error) {
    return failure(error, dict);
  }
  // Keep the cookie in step so /login renders in the same language.
  (await cookies()).set(LOCALE_COOKIE, locale, {
    sameSite: "lax",
    path: "/",
    maxAge: 60 * 60 * 24 * 365,
  });
  // Re-render everything in the (possibly) new language.
  redirect("/settings/account?saved=1");
}

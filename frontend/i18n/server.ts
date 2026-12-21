import "server-only";

import { cookies, headers } from "next/headers";

import { getCurrentUser } from "@/lib/session";

import { DEFAULT_LOCALE, LOCALE_COOKIE, isLocale, type Locale } from "./config";
import en, { type Dictionary } from "./dictionaries/en";
import es from "./dictionaries/es";

export const DICTIONARIES: Record<Locale, Dictionary> = { en, es };

/**
 * FR-201: the signed-in user's stored preference, then an explicit
 * cookie, then Accept-Language, then Spanish.
 */
export async function resolveLocale(): Promise<Locale> {
  const user = await getCurrentUser().catch(() => null);
  if (user && isLocale(user.preferred_locale)) return user.preferred_locale;

  const cookie = (await cookies()).get(LOCALE_COOKIE)?.value;
  if (isLocale(cookie)) return cookie;

  const accept = (await headers()).get("accept-language") ?? "";
  for (const part of accept.split(",")) {
    const tag = part.split(";")[0]?.trim().slice(0, 2).toLowerCase();
    if (isLocale(tag)) return tag;
  }
  return DEFAULT_LOCALE;
}

/** The zone every date is shown in. A runtime setting, not a build one. */
export function displayTimeZone(): string {
  return process.env.DISPLAY_TIMEZONE || "UTC";
}

export async function getServerI18n(): Promise<{
  locale: Locale;
  dict: Dictionary;
  timeZone: string;
}> {
  const locale = await resolveLocale();
  return { locale, dict: DICTIONARIES[locale], timeZone: displayTimeZone() };
}

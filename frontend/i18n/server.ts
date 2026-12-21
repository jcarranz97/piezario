import "server-only";

import { cookies, headers } from "next/headers";

import { DEFAULT_LOCALE, LOCALE_COOKIE, isLocale, type Locale } from "./config";
import en, { type Dictionary } from "./dictionaries/en";
import es from "./dictionaries/es";

const DICTIONARIES: Record<Locale, Dictionary> = { en, es };

/**
 * Resolve the locale: explicit cookie, then Accept-Language, then `es`
 * (FR-201). The user's stored preference joins the front of this chain
 * once sessions exist (Phase 1).
 */
export async function resolveLocale(): Promise<Locale> {
  const cookie = (await cookies()).get(LOCALE_COOKIE)?.value;
  if (isLocale(cookie)) return cookie;

  const accept = (await headers()).get("accept-language") ?? "";
  for (const part of accept.split(",")) {
    const tag = part.split(";")[0]?.trim().slice(0, 2).toLowerCase();
    if (isLocale(tag)) return tag;
  }
  return DEFAULT_LOCALE;
}

export async function getServerI18n(): Promise<{
  locale: Locale;
  dict: Dictionary;
}> {
  const locale = await resolveLocale();
  return { locale, dict: DICTIONARIES[locale] };
}

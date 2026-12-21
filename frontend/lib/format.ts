/** Formatting helpers safe for both server and client components. */

type When = { locale: string; timeZone: string };

function intlLocale(locale: string): string {
  return locale === "es" ? "es-MX" : "en-US";
}

/**
 * Dates are formatted in one configured zone (DISPLAY_TIMEZONE), not the
 * server's or the browser's, so a server render and a client render of
 * the same timestamp always agree.
 */
export function formatDate(iso: string, { locale, timeZone }: When): string {
  return new Intl.DateTimeFormat(intlLocale(locale), {
    dateStyle: "medium",
    timeZone,
  }).format(new Date(iso));
}

export function formatDateTime(iso: string, { locale, timeZone }: When): string {
  return new Intl.DateTimeFormat(intlLocale(locale), {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone,
  }).format(new Date(iso));
}

export function displayName(user: {
  username: string;
  display_name: string | null;
}): string {
  return user.display_name || user.username;
}

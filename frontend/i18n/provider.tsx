"use client";

import { createContext, useContext } from "react";

import type { Locale } from "./config";
import type { Dictionary } from "./dictionaries/en";

const I18nContext = createContext<{
  locale: Locale;
  dict: Dictionary;
  timeZone: string;
} | null>(
  null,
);

export function I18nProvider({
  locale,
  dict,
  timeZone,
  children,
}: {
  locale: Locale;
  dict: Dictionary;
  timeZone: string;
  children: React.ReactNode;
}) {
  return (
    <I18nContext.Provider value={{ locale, dict, timeZone }}>
      {children}
    </I18nContext.Provider>
  );
}

/** The dictionary for client components. */
export function useI18n(): {
  locale: Locale;
  dict: Dictionary;
  timeZone: string;
} {
  const value = useContext(I18nContext);
  if (!value) throw new Error("useI18n outside I18nProvider");
  return value;
}

import "server-only";

import { notFound } from "next/navigation";
import { cache } from "react";

import { getCatalogBySlug } from "./catalogs.api";
import { requireSession } from "./session";

/**
 * The catalog at `/{slug}` for the signed-in user. A non-member gets the
 * same notFound() as a missing slug (FR-170). Cached per request so the
 * layout and the page share one lookup.
 */
export const loadCatalog = cache(async (slug: string) => {
  const { user, token } = await requireSession();
  const catalog = await getCatalogBySlug(token, slug);
  if (!catalog) notFound();
  return { user, token, catalog };
});

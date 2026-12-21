"use client";

import Link from "next/link";
import { useSelectedLayoutSegments } from "next/navigation";

// First path segments that are application routes, not catalogs.
const APP_ROUTES = new Set(["catalogs", "settings", "admin", "login", "logout", "api"]);

/** "/ slug" after the app name while inside a catalog, as GitHub shows a repo. */
export function CatalogCrumb() {
  const [first] = useSelectedLayoutSegments();
  if (!first || first.startsWith("(") || APP_ROUTES.has(first)) return null;
  const slug = decodeURIComponent(first);
  return (
    <>
      <span className="text-lg text-muted" aria-hidden>
        /
      </span>
      <Link href={`/${first}`} className="text-lg font-semibold hover:underline">
        {slug}
      </Link>
    </>
  );
}

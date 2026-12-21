import { redirect } from "next/navigation";

import { listCatalogs } from "@/lib/catalogs.api";
import { requireSession } from "@/lib/session";

export const dynamic = "force-dynamic";

/**
 * Home. Most members belong to one catalog, so that is where they land;
 * anyone with none or several gets the list.
 */
export default async function HomePage() {
  const { token } = await requireSession();
  const catalogs = await listCatalogs(token);
  redirect(catalogs.length === 1 ? `/${catalogs[0].slug}` : "/catalogs");
}

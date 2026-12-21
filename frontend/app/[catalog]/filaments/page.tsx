import { FilamentsBrowser } from "@/components/inventory/filaments-browser";
import { loadCatalog } from "@/lib/catalog-context";
import { getCostSettings, listFilaments } from "@/lib/inventory.api";

export const dynamic = "force-dynamic";

export default async function FilamentsPage({ params }: { params: Promise<{ catalog: string }> }) {
  const { catalog: slug } = await params;
  const { token, catalog } = await loadCatalog(slug);
  const [filaments, rates] = await Promise.all([listFilaments(token, catalog.id), getCostSettings(token, catalog.id)]);
  return <FilamentsBrowser catalogId={catalog.id} slug={catalog.slug} filaments={filaments} rates={rates} />;
}

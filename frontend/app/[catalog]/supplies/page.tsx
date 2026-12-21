import { SuppliesBrowser } from "@/components/inventory/supplies-browser";
import { loadCatalog } from "@/lib/catalog-context";
import { getCostSettings, listSupplies } from "@/lib/inventory.api";

export const dynamic = "force-dynamic";

export default async function SuppliesPage({ params }: { params: Promise<{ catalog: string }> }) {
  const { catalog: slug } = await params;
  const { token, catalog } = await loadCatalog(slug);
  const [supplies, rates] = await Promise.all([listSupplies(token, catalog.id), getCostSettings(token, catalog.id)]);
  return <SuppliesBrowser catalogId={catalog.id} slug={catalog.slug} currency={rates.currency} supplies={supplies} />;
}

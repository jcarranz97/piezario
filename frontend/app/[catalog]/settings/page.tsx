import { CatalogSettingsForm } from "@/components/catalogs/catalog-settings-form";
import { loadCatalog } from "@/lib/catalog-context";

export const dynamic = "force-dynamic";

export default async function CatalogSettingsPage({
  params,
}: {
  params: Promise<{ catalog: string }>;
}) {
  const { catalog: slug } = await params;
  const { catalog } = await loadCatalog(slug);
  return <CatalogSettingsForm catalog={catalog} />;
}

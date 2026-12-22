import { CatalogSettingsForm } from "@/components/catalogs/catalog-settings-form";
import { PresetChoiceSettings } from "@/components/lab/preset-choice";
import { loadCatalog } from "@/lib/catalog-context";

export const dynamic = "force-dynamic";

export default async function CatalogSettingsPage({
  params,
}: {
  params: Promise<{ catalog: string }>;
}) {
  const { catalog: slug } = await params;
  const { catalog } = await loadCatalog(slug);
  return (
    <div className="flex flex-col gap-6">
      <CatalogSettingsForm catalog={catalog} />
      <div id="lab-presets" className="scroll-mt-20">
        <PresetChoiceSettings catalogId={catalog.id} />
      </div>
    </div>
  );
}

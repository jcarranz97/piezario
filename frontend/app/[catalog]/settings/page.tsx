import { CatalogSettingsForm } from "@/components/catalogs/catalog-settings-form";
import { CopiedFrom } from "@/components/catalogs/copied-from";
import { PresetChoiceSettings } from "@/components/lab/preset-choice";
import { loadCatalog } from "@/lib/catalog-context";
import { getImport } from "@/lib/sources.api";

export const dynamic = "force-dynamic";

export default async function CatalogSettingsPage({
  params,
}: {
  params: Promise<{ catalog: string }>;
}) {
  const { catalog: slug } = await params;
  const { token, catalog } = await loadCatalog(slug);
  const copied = catalog.source_type === "hosted" ? await getImport(token, catalog.id) : null;
  return (
    <div className="flex flex-col gap-6">
      <CatalogSettingsForm catalog={catalog} />
      {copied?.run.status === "ok" && <CopiedFrom from={copied} />}
      <div id="lab-presets" className="scroll-mt-20">
        <PresetChoiceSettings catalogId={catalog.id} />
      </div>
    </div>
  );
}

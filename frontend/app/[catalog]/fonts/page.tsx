import { FontBrowser } from "@/components/fonts/font-browser";
import { listFonts } from "@/lib/assets.api";
import { loadCatalog } from "@/lib/catalog-context";
import { assetUrl } from "@/lib/urls";

export const dynamic = "force-dynamic";

export default async function FontsPage({ params }: { params: Promise<{ catalog: string }> }) {
  const { catalog: slug } = await params;
  const { token, catalog } = await loadCatalog(slug);
  const { fonts } = await listFonts(token, catalog.id);
  // The set is whatever the catalog holds now, so the rules are written
  // per request. css_id is [a-z0-9-] only (FR-106).
  const css = fonts
    .map(
      (f) =>
        `@font-face{font-family:"${f.css_id}";src:url("${assetUrl(f)}") format("${f.format}");font-display:swap}`,
    )
    .join("\n");
  return (
    <>
      <style>{css}</style>
      <FontBrowser catalogId={catalog.id} fonts={fonts} />
    </>
  );
}

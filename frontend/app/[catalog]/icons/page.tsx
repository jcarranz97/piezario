import { IconBrowser } from "@/components/icons/icon-browser";
import { listIcons } from "@/lib/assets.api";
import { loadCatalog } from "@/lib/catalog-context";

export const dynamic = "force-dynamic";

export default async function IconsPage({ params }: { params: Promise<{ catalog: string }> }) {
  const { catalog: slug } = await params;
  const { token, catalog } = await loadCatalog(slug);
  const { icons, folders } = await listIcons(token, catalog.id);
  return <IconBrowser catalogId={catalog.id} icons={icons} folders={folders} />;
}

import { Printers } from "@/components/printers/printers";
import { loadCatalog } from "@/lib/catalog-context";

export const dynamic = "force-dynamic";

/** The Printers tab: the catalog's printers and what they are doing (FR-311). */
export default async function PrintersPage({ params }: { params: Promise<{ catalog: string }> }) {
  const { catalog: slug } = await params;
  const { catalog } = await loadCatalog(slug);
  return <Printers catalogId={catalog.id} slug={catalog.slug} isOwner={catalog.my_role === "owner"} />;
}

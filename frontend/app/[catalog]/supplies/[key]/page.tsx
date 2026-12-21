import Link from "next/link";
import { notFound } from "next/navigation";
import { LuArrowLeft } from "react-icons/lu";

import { SupplyDetail } from "@/components/inventory/supply-detail";
import { getServerI18n } from "@/i18n/server";
import { ApiError } from "@/lib/api";
import { loadCatalog } from "@/lib/catalog-context";
import { getCostSettings, getSupply, listSupplies } from "@/lib/inventory.api";

export const dynamic = "force-dynamic";

export default async function SupplyPage({ params }: { params: Promise<{ catalog: string; key: string }> }) {
  const { catalog: slug, key } = await params;
  const { token, catalog } = await loadCatalog(slug);
  const [{ dict }, rates, all] = await Promise.all([
    getServerI18n(),
    getCostSettings(token, catalog.id),
    listSupplies(token, catalog.id),
  ]);
  const supply = await getSupply(token, catalog.id, decodeURIComponent(key)).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  });
  const categories = [...new Set(all.map((s) => s.category).filter((c): c is string => Boolean(c)))];
  return (
    <div className="flex flex-col gap-4">
      <Link
        href={`/${catalog.slug}/supplies`}
        className="inline-flex items-center gap-1 self-start text-sm text-muted hover:text-foreground"
      >
        <LuArrowLeft className="size-4" aria-hidden />
        {dict.inventory.supplies.back}
      </Link>
      <h2 className="text-xl font-semibold">{supply.name}</h2>
      <SupplyDetail
        catalogId={catalog.id}
        slug={catalog.slug}
        currency={rates.currency}
        supply={supply}
        categories={categories}
      />
    </div>
  );
}

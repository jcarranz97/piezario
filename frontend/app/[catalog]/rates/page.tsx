import { Card } from "@heroui/react";

import { ImportYamlButton } from "@/components/inventory/import-yaml-button";
import { InventoryDifferences } from "@/components/inventory/inventory-differences";
import { RatesForm } from "@/components/inventory/rates-form";
import { getServerI18n } from "@/i18n/server";
import { loadCatalog } from "@/lib/catalog-context";
import { getCostSettings, getInventoryReview } from "@/lib/inventory.api";

export const dynamic = "force-dynamic";

export default async function RatesPage({ params }: { params: Promise<{ catalog: string }> }) {
  const { catalog: slug } = await params;
  const { token, catalog } = await loadCatalog(slug);
  const [{ dict }, rates, review] = await Promise.all([
    getServerI18n(),
    getCostSettings(token, catalog.id),
    getInventoryReview(token, catalog.id),
  ]);
  const hosted = catalog.source_type === "hosted";
  return (
    <div className="flex flex-col gap-4">
      <h2 className="text-lg font-semibold">{dict.catalog.tabs.rates}</h2>
      <div className="grid gap-6 xl:grid-cols-[1fr_380px]">
        <RatesForm catalogId={catalog.id} slug={catalog.slug} rates={rates} />
        <div className="flex flex-col gap-6">
          {hosted && (
            <Card>
              <Card.Header>
                <Card.Title>{dict.inventory.differences.uploadTitle}</Card.Title>
                <Card.Description>{dict.inventory.differences.uploadIntro}</Card.Description>
              </Card.Header>
              <Card.Content>
                <ImportYamlButton catalogId={catalog.id} />
              </Card.Content>
            </Card>
          )}
          {(hosted || review.differences.length > 0 || review.seeded) && (
            <InventoryDifferences catalogId={catalog.id} slug={catalog.slug} review={review} />
          )}
        </div>
      </div>
    </div>
  );
}

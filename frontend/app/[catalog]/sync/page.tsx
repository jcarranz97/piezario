import { Card } from "@heroui/react";
import { notFound } from "next/navigation";

import { PricingDifferences } from "@/components/costing/pricing-differences";
import { InventoryDifferences } from "@/components/inventory/inventory-differences";
import { SourceForm } from "@/components/sync/source-form";
import { SyncPanel } from "@/components/sync/sync-panel";
import { SyncReviewList } from "@/components/sync/sync-review";
import { getServerI18n } from "@/i18n/server";
import { loadCatalog } from "@/lib/catalog-context";
import { getPricingDifferences } from "@/lib/costing.api";
import { getInventoryReview } from "@/lib/inventory.api";
import { getSource, getSyncReview } from "@/lib/sources.api";

export const dynamic = "force-dynamic";

export default async function SyncPage({
  params,
}: {
  params: Promise<{ catalog: string }>;
}) {
  const { catalog: slug } = await params;
  const { token, catalog } = await loadCatalog(slug);
  if (catalog.source_type !== "github") notFound();
  const [{ dict }, source, review, inventory] = await Promise.all([
    getServerI18n(),
    getSource(token, catalog.id),
    getSyncReview(token, catalog.id),
    getInventoryReview(token, catalog.id),
  ]);
  const pricing = source ? await getPricingDifferences(token, catalog.id) : [];
  const t = dict.sync;
  const owner = catalog.my_role === "owner";

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_1fr]">
      <div className="flex flex-col gap-6">
        {source && <SyncPanel catalog={catalog} source={source} lastRun={review.sync} />}
        {source && <InventoryDifferences catalogId={catalog.id} slug={catalog.slug} review={inventory} />}
        <PricingDifferences slug={catalog.slug} differences={pricing} />
        {source && (
          <SyncReviewList
            catalog={catalog}
            awaiting={review.awaiting_review}
            changes={review.changes}
          />
        )}
        {!source && !owner && (
          <Card>
            <Card.Content className="py-8 text-center text-sm text-muted">
              {t.notLinked} {t.ownersOnly}
            </Card.Content>
          </Card>
        )}
      </div>
      <div className="flex flex-col gap-6">
        {owner ? (
          <SourceForm catalog={catalog} source={source} />
        ) : (
          source && (
            <Card>
              <Card.Header>
                <Card.Title>{t.title}</Card.Title>
                <Card.Description>{t.ownersOnly}</Card.Description>
              </Card.Header>
              <Card.Content className="text-sm">
                <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1">
                  <dt className="text-muted">{t.repoUrl}</dt>
                  <dd>{source.repo_full_name}</dd>
                  <dt className="text-muted">{t.branch}</dt>
                  <dd>{source.branch}</dd>
                  <dt className="text-muted">{t.interval}</dt>
                  <dd>
                    {t.intervals[String(source.sync_interval_minutes ?? "manual")] ??
                      `${source.sync_interval_minutes} min`}
                  </dd>
                </dl>
              </Card.Content>
            </Card>
          )
        )}
      </div>
    </div>
  );
}

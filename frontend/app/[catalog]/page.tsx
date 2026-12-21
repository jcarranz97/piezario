import { Card } from "@heroui/react";
import { LuBox } from "react-icons/lu";

import { ActivityFeed } from "@/components/catalogs/activity-feed";
import { getServerI18n } from "@/i18n/server";
import { loadCatalog } from "@/lib/catalog-context";
import { recentActivity } from "@/lib/catalogs.api";

export const dynamic = "force-dynamic";

export default async function CatalogPage({
  params,
}: {
  params: Promise<{ catalog: string }>;
}) {
  const { catalog: slug } = await params;
  const { token, catalog } = await loadCatalog(slug);
  const [{ dict }, activity] = await Promise.all([
    getServerI18n(),
    recentActivity(token, catalog.id),
  ]);
  const t = dict.catalog;

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
      <Card variant="transparent" className="py-16 text-center">
        <Card.Content className="flex flex-col items-center gap-2">
          <LuBox className="size-8 text-muted" aria-hidden />
          <p className="font-medium">{t.projectsEmptyTitle}</p>
          <p className="max-w-md text-sm text-muted">{t.projectsEmptyBody}</p>
        </Card.Content>
      </Card>
      <Card>
        <Card.Header>
          <Card.Title>{t.activity}</Card.Title>
        </Card.Header>
        <Card.Content>
          <ActivityFeed entries={activity} />
        </Card.Content>
      </Card>
    </div>
  );
}

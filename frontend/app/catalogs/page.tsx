import { Card } from "@heroui/react";
import Link from "next/link";
import { LuFolderTree, LuGithub, LuUpload } from "react-icons/lu";

import { NewCatalogButton } from "@/components/catalogs/new-catalog-button";
import { RoleChip } from "@/components/catalogs/role-chip";
import { getServerI18n } from "@/i18n/server";
import { listCatalogs } from "@/lib/catalogs.api";
import { requireSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function CatalogsPage() {
  const { token } = await requireSession();
  const [{ dict }, catalogs] = await Promise.all([
    getServerI18n(),
    listCatalogs(token),
  ]);
  const t = dict.catalogs;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">{t.heading}</h1>
          <p className="text-sm text-muted">{t.subheading}</p>
        </div>
        <NewCatalogButton />
      </div>

      {catalogs.length === 0 ? (
        <Card variant="transparent" className="py-16 text-center">
          <Card.Content className="flex flex-col items-center gap-2">
            <LuFolderTree className="size-8 text-muted" aria-hidden />
            <p className="font-medium">{t.emptyTitle}</p>
            <p className="max-w-md text-sm text-muted">{t.emptyBody}</p>
          </Card.Content>
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {catalogs.map((c) => (
            <Link key={c.id} href={`/${c.slug}`} className="group">
              <Card className="h-full transition group-hover:shadow-md">
                <Card.Header>
                  <div className="flex items-start justify-between gap-2">
                    <Card.Title>{c.name}</Card.Title>
                    <RoleChip role={c.my_role} />
                  </div>
                  <Card.Description>/{c.slug}</Card.Description>
                </Card.Header>
                <Card.Content>
                  {c.description && (
                    <p className="line-clamp-2 text-sm text-muted">{c.description}</p>
                  )}
                </Card.Content>
                <Card.Footer className="flex items-center gap-4 text-xs text-muted">
                  <span className="flex items-center gap-1">
                    {c.source_type === "github" ? (
                      <LuGithub aria-hidden />
                    ) : (
                      <LuUpload aria-hidden />
                    )}
                    {t.sources[c.source_type]}
                  </span>
                  <span>
                    {c.project_count} {c.project_count === 1 ? t.projectOne : t.projects}
                  </span>
                  <span>
                    {c.member_count} {c.member_count === 1 ? t.memberOne : t.members}
                  </span>
                </Card.Footer>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

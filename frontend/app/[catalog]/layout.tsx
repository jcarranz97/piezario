import Link from "next/link";
import { LuGithub, LuUpload } from "react-icons/lu";

import { CatalogMenu } from "@/components/catalogs/catalog-menu";
import { CatalogSubheader } from "@/components/catalogs/catalog-subheader";
import { CatalogTabs } from "@/components/catalogs/catalog-tabs";
import { RoleChip } from "@/components/catalogs/role-chip";
import { getServerI18n } from "@/i18n/server";
import { loadCatalog } from "@/lib/catalog-context";

export const dynamic = "force-dynamic";

export default async function CatalogLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ catalog: string }>;
}) {
  const { catalog: slug } = await params;
  const [{ dict }, { catalog }] = await Promise.all([
    getServerI18n(),
    loadCatalog(slug),
  ]);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-semibold">
            <Link href={`/${catalog.slug}`} className="hover:underline">
              {catalog.name}
            </Link>
          </h1>
          <CatalogMenu slug={catalog.slug} synced={catalog.source_type === "github"} />
          <RoleChip role={catalog.my_role} />
        </div>
        <p className="flex items-center gap-2 text-sm text-muted">
          <span>/{catalog.slug}</span>
          <span aria-hidden>·</span>
          {catalog.source_type === "github" ? (
            <LuGithub aria-hidden />
          ) : (
            <LuUpload aria-hidden />
          )}
          <span>{dict.catalogs.sources[catalog.source_type]}</span>
        </p>
        {catalog.description && (
          <p className="mt-1 max-w-3xl text-sm">{catalog.description}</p>
        )}
      </div>
      <CatalogSubheader slug={catalog.slug} />
      <CatalogTabs slug={catalog.slug} />
      {children}
    </div>
  );
}

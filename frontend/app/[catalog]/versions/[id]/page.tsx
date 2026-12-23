import { Card } from "@heroui/react";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { LuArrowLeft } from "react-icons/lu";

import { ChangedFiles, VersionMarks, versionTitle } from "@/components/versions/version-summary";
import { getServerI18n } from "@/i18n/server";
import { loadCatalog } from "@/lib/catalog-context";
import { formatDateTime } from "@/lib/format";
import { getProject } from "@/lib/projects.api";
import { isUuidLike, projectUrl, versionsUrl } from "@/lib/urls";
import { getVersions } from "@/lib/versions.api";

export const dynamic = "force-dynamic";

const PAGE = 30;

/** A project's history, the latest first (FR-328). */
export default async function VersionsPage({
  params,
  searchParams,
}: {
  params: Promise<{ catalog: string; id: string }>;
  searchParams: Promise<{ from?: string }>;
}) {
  const { catalog: slug, id } = await params;
  if (!isUuidLike(id)) notFound();
  const offset = Math.max(0, Math.trunc(Number((await searchParams).from)) || 0);
  const { token, catalog } = await loadCatalog(slug);
  const [{ dict, locale, timeZone }, project] = await Promise.all([getServerI18n(), getProject(token, id)]);
  if (!project) notFound();
  if (!project.editable) redirect(projectUrl(catalog.slug, project.path));
  const page = await getVersions(token, id, PAGE, offset);
  const t = dict.versions;

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-4">
      <div className="flex flex-col gap-2">
        <Link
          href={projectUrl(catalog.slug, project.path)}
          className="flex items-center gap-1 text-sm text-muted hover:text-foreground"
        >
          <LuArrowLeft className="size-4" aria-hidden />
          {project.title}
        </Link>
        <h2 className="text-xl font-semibold">{t.heading}</h2>
        <p className="text-sm text-muted">{t.intro}</p>
      </div>
      <ol className="flex flex-col gap-3">
        {page.items.map((v) => (
          <li key={v.number}>
            <Card>
              <Card.Content className="flex flex-row gap-4">
                <span className="w-10 shrink-0 text-lg font-semibold tabular-nums text-muted">v{v.number}</span>
                <div className="flex min-w-0 flex-1 flex-col gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Link
                        href={versionsUrl(catalog.slug, id, v.number)}
                        className="min-w-0 break-words font-medium hover:underline"
                      >
                        {versionTitle(v, dict)}
                      </Link>
                      <VersionMarks version={v} current={v.number === page.current} dict={dict} />
                    </div>
                    <p className="text-xs text-muted">
                      {[v.author, formatDateTime(v.created_at, { locale, timeZone })].filter(Boolean).join(" · ")}
                    </p>
                  </div>
                  {v.event === "first" ? (
                    <p className="text-xs text-muted">{t.filesHeld.replace("{n}", String(v.files))}</p>
                  ) : (
                    <ChangedFiles changes={v.changes} dict={dict} />
                  )}
                </div>
              </Card.Content>
            </Card>
          </li>
        ))}
      </ol>
      {page.total > PAGE && (
        <nav className="flex justify-between text-sm">
          {offset > 0 ? (
            <Link href={`${versionsUrl(catalog.slug, id)}?from=${Math.max(0, offset - PAGE)}`} className="underline">
              {t.newer}
            </Link>
          ) : (
            <span />
          )}
          {offset + PAGE < page.total && (
            <Link href={`${versionsUrl(catalog.slug, id)}?from=${offset + PAGE}`} className="underline">
              {t.older}
            </Link>
          )}
        </nav>
      )}
    </div>
  );
}

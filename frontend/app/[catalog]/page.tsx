import { Card } from "@heroui/react";
import { buttonVariants } from "@heroui/styles";
import Link from "next/link";
import { LuBox, LuGithub } from "react-icons/lu";

import { ActivityFeed } from "@/components/catalogs/activity-feed";
import { ImportPanel, ImportRunning } from "@/components/catalogs/import-panel";
import { NewProjectButton } from "@/components/projects/new-project-button";
import { ProjectCard } from "@/components/projects/project-card";
import { ProjectFilters } from "@/components/projects/project-filters";
import { fill } from "@/i18n/format";
import { getServerI18n } from "@/i18n/server";
import { loadCatalog } from "@/lib/catalog-context";
import { recentActivity } from "@/lib/catalogs.api";
import { listProjects } from "@/lib/projects.api";
import { getImport, getSource } from "@/lib/sources.api";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 48;

type Search = Promise<Record<string, string | string[] | undefined>>;

function one(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default async function CatalogPage({
  params,
  searchParams,
}: {
  params: Promise<{ catalog: string }>;
  searchParams: Search;
}) {
  const { catalog: slug } = await params;
  const query = await searchParams;
  const { token, catalog } = await loadCatalog(slug);
  const page = Math.max(1, Number(one(query.page)) || 1);
  const caps = query.cap === undefined ? [] : [query.cap].flat();
  const [{ dict }, result] = await Promise.all([
    getServerI18n(),
    listProjects(token, catalog.id, {
      search: one(query.q),
      category: one(query.category),
      tag: one(query.tag),
      place: one(query.place),
      capabilities: caps,
      archived: one(query.archived) === "1",
      unreleased: one(query.unreleased) === "1",
      limit: PAGE_SIZE,
      offset: (page - 1) * PAGE_SIZE,
    }),
  ]);
  const t = dict.projects;

  // An empty catalog: say what to do next, and show what has happened.
  if (result.facets.categories.length === 0 && result.total === 0 && catalog.project_count === 0) {
    const [source, copy, activity] = await Promise.all([
      catalog.source_type === "github" ? getSource(token, catalog.id) : null,
      catalog.source_type === "hosted" ? getImport(token, catalog.id) : null,
      recentActivity(token, catalog.id),
    ]);
    let title = t.emptyHostedTitle;
    let body = t.emptyHostedBody;
    let toSync = false;
    if (catalog.source_type === "github" && !source) {
      title = t.emptyUnlinkedTitle;
      body = catalog.my_role === "owner" ? t.emptyUnlinkedOwner : t.emptyUnlinkedEditor;
      toSync = true;
    } else if (catalog.source_type === "github") {
      title = t.emptyNotSyncedTitle;
      body = t.emptyNotSyncedBody;
      toSync = true;
    }
    const activityCard = (
      <Card>
        <Card.Header>
          <Card.Title>{dict.catalog.activity}</Card.Title>
        </Card.Header>
        <Card.Content>
          <ActivityFeed entries={activity} />
        </Card.Content>
      </Card>
    );
    const copying = copy?.run.status === "running";
    const failed = copy?.run.status === "failed";
    if (copy && failed) {
      title = fill(dict.imports.failed, { repo: copy.repo_full_name });
      const reason = (copy.run.error_code && dict.errors.codes[copy.run.error_code]) || copy.run.error;
      body = [reason, dict.imports.failedBody].filter(Boolean).join(" ");
    }
    if (copy?.run.status === "ok") {
      // Copied without its projects: say what did arrive.
      const parts = copy.parts.map((p) => dict.imports.parts[p]).join(", ");
      body = `${fill(dict.imports.done, { repo: copy.repo_full_name, parts })} ${body}`;
    }
    const canCopy = catalog.source_type === "hosted" && catalog.my_role === "owner" && copy?.run.status !== "ok";
    if (copy && copying) {
      return (
        <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
          <Card variant="transparent" className="py-16 text-center">
            <Card.Content>
              <ImportRunning repo={copy.repo_full_name} />
            </Card.Content>
          </Card>
          {activityCard}
        </div>
      );
    }
    return (
      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <Card variant="transparent" className="py-16 text-center">
          <Card.Content className="flex flex-col items-center gap-3">
            {toSync ? (
              <LuGithub className="size-8 text-muted" aria-hidden />
            ) : (
              <LuBox className="size-8 text-muted" aria-hidden />
            )}
            <p className="font-medium">{title}</p>
            <p className="max-w-md text-sm text-muted">{body}</p>
            <div className="flex flex-wrap justify-center gap-2">
              {toSync && (
                <Link
                  href={`/${catalog.slug}/sync`}
                  className={buttonVariants({ variant: "secondary" })}
                >
                  {t.goToSync}
                </Link>
              )}
              <NewProjectButton
                catalogId={catalog.id}
                slug={catalog.slug}
                github={catalog.source_type === "github"}
                categories={[]}
              />
              {/* A new attempt starts it over closed, or open with its reason. */}
              {canCopy && <ImportPanel key={copy?.run.id ?? "new"} catalog={catalog} last={copy} />}
            </div>
          </Card.Content>
        </Card>
        {activityCard}
      </div>
    );
  }

  const pages = Math.max(1, Math.ceil(result.total / PAGE_SIZE));
  const pageHref = (n: number) => {
    const next = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (key === "page" || value === undefined) continue;
      [value].flat().forEach((v) => next.append(key, v));
    }
    if (n > 1) next.set("page", String(n));
    const qs = next.toString();
    return qs ? `/${catalog.slug}?${qs}` : `/${catalog.slug}`;
  };

  const newProject = (
    <NewProjectButton
      catalogId={catalog.id}
      slug={catalog.slug}
      github={catalog.source_type === "github"}
      categories={result.facets.categories.map((c) => c.value)}
    />
  );

  return (
    <div className="flex flex-col gap-5">
      <ProjectFilters
        categories={result.facets.categories}
        tags={result.facets.tags}
        capabilities={result.facets.capabilities}
        places={result.facets.places}
        archivedCount={result.archived_count}
        unreleasedCount={result.unreleased_count}
      />
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-muted">
          {result.total === 1 ? t.countOne : fill(t.count, { count: String(result.total) })}
        </p>
        {newProject}
      </div>
      {result.items.length === 0 ? (
        <p className="py-12 text-center text-sm text-muted">{t.noMatches}</p>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {result.items.map((project) => (
            <ProjectCard key={project.id} slug={catalog.slug} project={project} dict={dict} />
          ))}
        </div>
      )}
      {pages > 1 && (
        <nav className="flex items-center justify-center gap-3 text-sm">
          {page > 1 && (
            <Link href={pageHref(page - 1)} className="hover:underline">
              {t.previous}
            </Link>
          )}
          <span className="text-muted">
            {fill(t.page, { page: String(page), pages: String(pages) })}
          </span>
          {page < pages && (
            <Link href={pageHref(page + 1)} className="hover:underline">
              {t.next}
            </Link>
          )}
        </nav>
      )}
    </div>
  );
}

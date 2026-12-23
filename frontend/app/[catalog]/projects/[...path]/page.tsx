import { Alert, Card, Chip } from "@heroui/react";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { buttonVariants } from "@heroui/styles";
import { LuArrowLeft, LuFlaskConical, LuPencil } from "react-icons/lu";

import { ChangePicker } from "@/components/changes/change-picker";
import { TryingBand } from "@/components/changes/trying-band";
import { CostCard } from "@/components/costing/cost-card";
import { Customizer } from "@/components/customizer/customizer";
import { PastPrints } from "@/components/printers/print-queue";
import { ArchiveButton } from "@/components/projects/archive-button";
import { DownloadAllButton } from "@/components/projects/download-all-button";
import { FileList } from "@/components/projects/file-list";
import { Readme } from "@/components/projects/readme";
import { SellingLinks } from "@/components/projects/selling-links";
import { UploadPanel } from "@/components/projects/upload-panel";
import { ScrollToTop } from "@/components/ui/scroll-to-top";
import { getServerI18n } from "@/i18n/server";
import { loadCatalog } from "@/lib/catalog-context";
import { formatDate } from "@/lib/format";
import { getCostCard } from "@/lib/costing.api";
import { getChanges, getReleases } from "@/lib/changes.api";
import { getCustomizer, getCustomizerRuns } from "@/lib/customizer.api";
import { getProjectPrints } from "@/lib/printers.api";
import { lookupProject } from "@/lib/projects.api";
import { fileUrl, projectUrl } from "@/lib/urls";

export const dynamic = "force-dynamic";

function decodeSegment(segment: string): string {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

export default async function ProjectPage({
  params,
  searchParams,
}: {
  params: Promise<{ catalog: string; path: string[] }>;
  searchParams: Promise<{ filament?: string; change?: string; release?: string }>;
}) {
  const { catalog: slug, path: segments } = await params;
  const { filament, change, release } = await searchParams;
  const number = (text?: string) => (text && /^[1-9]\d{0,8}$/.test(text) ? Number(text) : undefined);
  const path = segments.map(decodeSegment).join("/");
  const { token, catalog } = await loadCatalog(slug);
  const [{ dict, locale }, lookup] = await Promise.all([
    getServerI18n(),
    lookupProject(token, catalog.id, path, { change: number(change), release: number(release) }),
  ]);
  if (!lookup) notFound();
  // FR-062: an old path forwards to where the project lives now.
  if (lookup.redirect_to) redirect(projectUrl(catalog.slug, lookup.redirect_to));
  const project = lookup.project;
  if (!project) notFound();
  const [cost, customizer, runs, prints, history, releases] = await Promise.all([
    getCostCard(token, project.id, filament),
    project.customize ? getCustomizer(token, project.id) : null,
    project.customize ? getCustomizerRuns(token, project.id) : [],
    getProjectPrints(token, project.id),
    project.head ? getChanges(token, project.origin_id, 8, 0) : null,
    project.head ? getReleases(token, project.origin_id) : [],
  ]);
  const shown = project.change;
  const isReleased = shown !== null && shown === project.released_change;
  const readOnly = project.head !== null && !project.editable;

  const t = dict.project;
  const tp = dict.projects;
  const images = project.files.filter((f) => f.kind === "image");
  const facts: [string, string][] = [];
  if (project.status) facts.push([t.status, project.status]);
  if (project.declared_date)
    facts.push([t.date, formatDate(project.declared_date, { locale, timeZone: "UTC" })]);
  if (project.materials.length) facts.push([t.materials, project.materials.join(", ")]);
  if (project.printers.length) facts.push([t.printers, project.printers.join(", ")]);
  if (project.profiles.length) facts.push([t.profiles, project.profiles.join(", ")]);
  if (project.yield_units > 1) facts.push([t.yield, String(project.yield_units)]);
  if (project.license) facts.push([t.license, project.license]);

  const crumbs = project.categories.map((name, i) => ({
    name,
    href: `/${catalog.slug}?category=${encodeURIComponent(project.categories.slice(0, i + 1).join("/"))}`,
  }));

  return (
    <div className="flex flex-col gap-6">
      <ScrollToTop deps={project.id} />
      <div className="flex flex-col gap-2">
        <nav className="flex flex-wrap items-center gap-1 text-sm text-muted">
          <Link href={`/${catalog.slug}`} className="flex items-center gap-1 hover:text-foreground">
            <LuArrowLeft className="size-4" aria-hidden />
            {t.back}
          </Link>
          {crumbs.map((c) => (
            <span key={c.href} className="flex items-center gap-1">
              <span aria-hidden>/</span>
              <Link href={c.href} className="hover:text-foreground">
                {c.name}
              </Link>
            </span>
          ))}
        </nav>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h2 className="text-xl font-semibold">{project.title}</h2>
            {history && shown !== null && (
              <ChangePicker slug={catalog.slug} project={project} changes={history.items} releases={releases} />
            )}
          </div>
          {project.head !== null && (
            <div className="flex flex-wrap gap-2">
              {isReleased && project.head !== shown && (
                <Link
                  href={projectUrl(catalog.slug, project.path, project.head)}
                  className={buttonVariants({ variant: "secondary", size: "sm" })}
                >
                  <LuFlaskConical className="size-4" aria-hidden />
                  {dict.changes.tryLatest.replace("{n}", String(project.head))}
                </Link>
              )}
              <Link href={`/${catalog.slug}/edit/${project.origin_id}`} className={buttonVariants({ variant: "secondary", size: "sm" })}>
                <LuPencil className="size-4" aria-hidden />
                {t.edit}
              </Link>
            </div>
          )}
          {/* A repository's project has no edit page to archive it from. */}
          {project.head === null && !project.archived && (
            <ArchiveButton projectId={project.id} slug={catalog.slug} archived={false} size="sm" />
          )}
        </div>
        {project.description && <p className="max-w-3xl text-muted">{project.description}</p>}
        <div className="flex flex-wrap gap-1">
          {project.capabilities.map((c) => (
            <Chip key={c} size="sm" variant="soft">
              {tp.capabilityLabels[c] ?? c}
            </Chip>
          ))}
          {project.tags.map((tag) => (
            <Link key={tag} href={`/${catalog.slug}?tag=${encodeURIComponent(tag)}`}>
              <Chip size="sm" variant="tertiary">
                #{tag}
              </Chip>
            </Link>
          ))}
        </div>
      </div>

      {shown !== null && !isReleased && (
        <TryingBand slug={catalog.slug} catalogId={catalog.id} project={project} />
      )}
      {project.archived && (
        <Alert>
          <Alert.Indicator />
          <Alert.Content>
            <Alert.Title>{t.archive.title}</Alert.Title>
            <Alert.Description>{t.archive.body}</Alert.Description>
            <div className="mt-2">
              <ArchiveButton projectId={project.id} slug={catalog.slug} archived size="sm" />
            </div>
          </Alert.Content>
        </Alert>
      )}
      {project.server_only && (
        <Alert status="accent">
          <Alert.Indicator />
          <Alert.Content>
            <Alert.Title>{t.serverOnlyTitle}</Alert.Title>
            <Alert.Description>{t.serverOnlyBody.replace("{path}", project.path)}</Alert.Description>
          </Alert.Content>
        </Alert>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="flex min-w-0 flex-col gap-6">
          {images.length > 0 && (
            <div className="flex gap-3 overflow-x-auto pb-1">
              {images.slice(0, 12).map((img) => (
                <a key={img.id} href={fileUrl(img.id)} target="_blank" rel="noreferrer" className="shrink-0">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={fileUrl(img.id)}
                    alt={img.name}
                    loading="lazy"
                    className={`h-48 rounded-lg border border-separator object-cover ${img.id === project.cover_file_id ? "" : "opacity-95"}`}
                  />
                </a>
              ))}
            </div>
          )}
          {customizer && <Customizer key={project.id} projectId={project.id} form={customizer} runs={runs} />}
          <Card>
            <Card.Header>
              <Card.Title>{t.readme}</Card.Title>
            </Card.Header>
            <Card.Content>
              {project.has_readme && project.body ? (
                <Readme body={project.body} files={project.files} />
              ) : (
                <p className="text-sm text-muted">{t.noReadme}</p>
              )}
            </Card.Content>
          </Card>
        </div>

        <div className="flex flex-col gap-6">
          {cost && <CostCard card={cost} projectId={project.id} slug={catalog.slug} />}
          <SellingLinks key={`sold-${project.id}`} projectId={project.id} listings={project.listings} />
          {facts.length > 0 && (
            <Card>
              <Card.Header>
                <Card.Title>{t.facts}</Card.Title>
              </Card.Header>
              <Card.Content>
                <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
                  {facts.map(([label, value]) => (
                    <div key={label} className="contents">
                      <dt className="text-muted">{label}</dt>
                      <dd className="break-words">{value}</dd>
                    </div>
                  ))}
                  {project.source_url && (
                    <div className="contents">
                      <dt className="text-muted">{t.source}</dt>
                      <dd className="break-all">
                        {/^https?:\/\//i.test(project.source_url) ? (
                          <a href={project.source_url} target="_blank" rel="noreferrer" className="underline">
                            {project.source_url}
                          </a>
                        ) : (
                          project.source_url
                        )}
                      </dd>
                    </div>
                  )}
                </dl>
              </Card.Content>
            </Card>
          )}
          <Card>
            <Card.Header>
              <Card.Title>{t.files}</Card.Title>
            </Card.Header>
            <Card.Content>
              <div className="flex flex-col gap-4">
                {(project.files.length > 1 || project.server_only) && (
                  <DownloadAllButton
                    label={project.server_only ? t.downloadFolder : undefined}
                    projectId={project.id}
                    totalBytes={project.files.reduce((sum, f) => sum + f.size_bytes, 0)}
                  />
                )}
                <FileList
                  files={project.files}
                  dict={dict}
                  slug={catalog.slug}
                  originId={project.origin_id}
                  readOnly={readOnly}
                />
              </div>
            </Card.Content>
          </Card>
          <Card>
            <Card.Header>
              <Card.Title>{t.upload.title}</Card.Title>
            </Card.Header>
            <Card.Content>
              {readOnly ? (
                <p className="text-sm text-muted">{dict.changes.olderReadOnly}</p>
              ) : (
                <UploadPanel projectId={project.id} github={catalog.source_type === "github" && !project.server_only} />
              )}
            </Card.Content>
          </Card>
          {prints.length > 0 && (
            <Card>
              <Card.Header>
                <Card.Title>{dict.printing.ofProject}</Card.Title>
              </Card.Header>
              <Card.Content>
                <PastPrints jobs={prints} slug={catalog.slug} withPrinter />
              </Card.Content>
            </Card>
          )}
          {project.import_warnings.length > 0 && (
            <Alert status="warning">
              <Alert.Indicator />
              <Alert.Content>
                <Alert.Title>{t.warnings}</Alert.Title>
                <Alert.Description>{project.import_warnings.join(" ")}</Alert.Description>
              </Alert.Content>
            </Alert>
          )}
        </div>
      </div>
    </div>
  );
}

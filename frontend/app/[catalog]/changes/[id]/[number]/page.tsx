import { Card, Chip } from "@heroui/react";
import { buttonVariants } from "@heroui/styles";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { LuArrowLeft, LuDownload, LuFlaskConical } from "react-icons/lu";

import { Diff } from "@/components/changes/diff";
import { RestoreButton, ChangeTools } from "@/components/changes/change-actions";
import { ReleaseButton } from "@/components/changes/release-button";
import { ChangeMarks, changeTitle } from "@/components/changes/change-summary";
import { getServerI18n } from "@/i18n/server";
import { loadCatalog } from "@/lib/catalog-context";
import { formatDateTime } from "@/lib/format";
import { getProject } from "@/lib/projects.api";
import { formatBytes, isUuidLike, projectUrl, changesUrl } from "@/lib/urls";
import { compareChanges, getChange, getChangeText } from "@/lib/changes.api";

export const dynamic = "force-dynamic";

const READABLE = new Set(["script", "doc"]);

/** One change: what it changed, its files, and the way back to it. */
export default async function ChangePage({
  params,
  searchParams,
}: {
  params: Promise<{ catalog: string; id: string; number: string }>;
  searchParams: Promise<{ file?: string; with?: string }>;
}) {
  const { catalog: slug, id, number } = await params;
  const { file, with: other } = await searchParams;
  if (!isUuidLike(id) || !/^[1-9]\d{0,8}$/.test(number)) notFound();
  const { token, catalog } = await loadCatalog(slug);
  const [{ dict, locale, timeZone }, project] = await Promise.all([getServerI18n(), getProject(token, id)]);
  if (!project) notFound();
  if (!project.editable) redirect(projectUrl(catalog.slug, project.path));
  const v = await getChange(token, id, Number(number));
  if (!v) notFound();
  const current = project.head ?? 0;
  const isCurrent = v.number === current;
  // With the current one if asked for; else with the one before.
  const withCurrent = other === "current" && !isCurrent;
  const shown = v.listing.find((f) => f.path === file && READABLE.has(f.kind) && !f.purged);
  const [comparison, text] = await Promise.all([
    withCurrent
      ? compareChanges(token, id, v.number, current)
      : v.number > 1
        ? compareChanges(token, id, v.number - 1, v.number)
        : null,
    shown ? getChangeText(token, id, v.number, shown.path) : null,
  ]);
  const t = dict.changes;
  const here = changesUrl(catalog.slug, id, v.number);
  const labels = { added: t.added, changed: t.changed, renamed: t.renamed, removed: t.removed };
  const rest = v.message.split("\n").slice(1).join("\n").trim();

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
      <div className="flex flex-col gap-2">
        <Link
          href={changesUrl(catalog.slug, id)}
          className="flex items-center gap-1 text-sm text-muted hover:text-foreground"
        >
          <LuArrowLeft className="size-4" aria-hidden />
          {project.title} · {t.heading}
        </Link>
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-xl font-semibold">
            #{v.number} · {changeTitle(v, dict)}
          </h2>
          <ChangeMarks change={v} released={project.release} latest={isCurrent} dict={dict} />
        </div>
        {rest && <p className="whitespace-pre-wrap text-sm">{rest}</p>}
        <p className="text-sm text-muted">
          {[v.author, formatDateTime(v.created_at, { locale, timeZone }), v.path !== project.path ? v.path : null]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {v.purged_at && <p className="text-sm text-warning">{t.purgedBody}</p>}
        <div className="flex flex-wrap items-start gap-2">
          <Link
            href={projectUrl(catalog.slug, project.path, v.number === project.released_change ? null : v.number)}
            className={buttonVariants({ variant: "primary", size: "sm" })}
          >
            <LuFlaskConical className="size-4" aria-hidden /> {t.open}
          </Link>
          {v.number !== project.released_change && !v.listing.some((f) => f.purged) && (
            <ReleaseButton
              slug={catalog.slug}
              catalogId={catalog.id}
              project={{ ...project, change: v.number }}
              variant="secondary"
            />
          )}
          {!isCurrent && !v.listing.some((f) => f.purged) && (
            <RestoreButton slug={catalog.slug} projectId={id} path={project.path} number={v.number} />
          )}
          <ChangeTools
            key={`${v.number}:${v.message}:${v.kept}`}
            projectId={id}
            change={v}
            whole={!v.listing.some((f) => f.purged)}
          />
        </div>
      </div>

      {comparison && (
        <Card>
          <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2">
            <Card.Title>
              {withCurrent ? t.sinceThis.replace("{n}", String(current)) : t.whatChanged}
            </Card.Title>
            {!isCurrent && (
              <Link href={withCurrent ? here : `${here}?with=current`} scroll={false} className="text-sm underline">
                {withCurrent ? t.compareBefore : t.compareCurrent}
              </Link>
            )}
          </Card.Header>
          <Card.Content className="flex flex-col gap-4">
            {comparison.files.length === 0 && <p className="text-sm text-muted">{t.noFiles}</p>}
            {comparison.files.map((f) => (
              <section key={f.path} className="flex flex-col gap-1.5">
                <h3 className="flex flex-wrap items-center gap-2 text-sm">
                  <Chip
                    size="sm"
                    variant="soft"
                    color={f.status === "added" ? "success" : f.status === "removed" ? "danger" : "accent"}
                  >
                    {labels[f.status]}
                  </Chip>
                  <span className="min-w-0 break-all font-mono text-xs">
                    {f.from_path ? `${f.from_path} → ${f.path}` : f.path}
                  </span>
                  {f.reason && f.reason !== "binary" && (
                    <span className="text-xs text-muted">{f.reason === "large" ? t.tooLong : t.purged}</span>
                  )}
                </h3>
                {f.diff && <Diff text={f.diff} />}
              </section>
            ))}
          </Card.Content>
        </Card>
      )}

      <Card>
        <Card.Header>
          <Card.Title>{t.filesOf.replace("{n}", String(v.number))}</Card.Title>
          <Card.Description>
            {v.files} · {formatBytes(v.size_bytes)}
          </Card.Description>
        </Card.Header>
        <Card.Content>
          <ul className="flex flex-col divide-y divide-separator">
            {v.listing.map((f) => {
              const href = `/api/changes/projects/${id}/changes/${v.number}/link?path=${encodeURIComponent(f.path)}`;
              const readable = READABLE.has(f.kind) && !f.purged;
              return (
                <li key={f.path} className="flex flex-col gap-2 py-1.5">
                  <div className="flex items-center gap-2 text-sm">
                    <span className={`min-w-0 flex-1 truncate ${f.purged ? "text-muted line-through" : ""}`} title={f.path}>
                      {readable ? (
                        <Link
                          href={shown?.path === f.path ? here : `${here}?file=${encodeURIComponent(f.path)}`}
                          scroll={false}
                          className="hover:underline"
                        >
                          {f.path}
                        </Link>
                      ) : (
                        f.path
                      )}
                    </span>
                    <span className="shrink-0 text-xs text-muted">{f.purged ? t.purged : formatBytes(f.size_bytes)}</span>
                    {!f.purged && (
                      <a
                        href={href}
                        className="rounded-md p-1.5 text-muted hover:bg-default hover:text-foreground"
                        aria-label={`${dict.project.download}: ${f.path}`}
                      >
                        <LuDownload className="size-4" aria-hidden />
                      </a>
                    )}
                    {!f.purged && !isCurrent && (
                      <RestoreButton slug={catalog.slug} projectId={id} path={project.path} number={v.number} file={f.path} />
                    )}
                  </div>
                  {shown?.path === f.path && (
                    <pre className="max-h-[32rem] overflow-auto rounded-lg border border-separator p-3 text-xs leading-5">
                      <code>{text ?? t.tooLong}</code>
                    </pre>
                  )}
                </li>
              );
            })}
          </ul>
        </Card.Content>
      </Card>
    </div>
  );
}

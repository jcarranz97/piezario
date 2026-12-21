"use client";

import { Button, Card, Chip, Spinner } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useEffect, useState, useTransition } from "react";
import { LuRefreshCw } from "react-icons/lu";

import { syncNowAction } from "@/actions/sources.action";
import { FormAlert } from "@/components/ui/form-alert";
import { fill } from "@/i18n/format";
import { useI18n } from "@/i18n/provider";
import { formatDateTime } from "@/lib/format";
import type { Catalog, Source, SyncRun } from "@/lib/types";

const STAT_ORDER = [
  "projects_created",
  "projects_updated",
  "projects_moved",
  "projects_suspected_moved",
  "projects_removed",
  "files_imported",
];

/** Status, "Sync now", and a quiet refresh while a sync runs. */
export function SyncPanel({
  catalog,
  source,
  lastRun,
}: {
  catalog: Catalog;
  source: Source;
  lastRun: SyncRun | null;
}) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.sync;
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const running = source.last_status === "running";

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => router.refresh(), 3000);
    return () => clearInterval(timer);
  }, [running, router]);

  const failedMessage =
    source.last_status === "failed"
      ? (lastRun?.error_code && dict.errors.codes[lastRun.error_code]) ||
        source.last_error
      : null;

  return (
    <Card>
      <Card.Header className="flex-row items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <Card.Title>{t.status}</Card.Title>
          <div className="flex items-center gap-2">
            <Chip
              size="sm"
              color={
                source.last_status === "ok"
                  ? "success"
                  : source.last_status === "failed"
                    ? "danger"
                    : "default"
              }
            >
              {running && <Spinner size="sm" />}
              {t.statuses[source.last_status]}
            </Chip>
            <span className="text-sm text-muted">{source.repo_full_name}</span>
          </div>
        </div>
        <Button
          isDisabled={running || pending}
          onPress={() =>
            startTransition(async () => {
              const result = await syncNowAction(catalog.id, catalog.slug);
              setError(result.error);
            })
          }
        >
          <LuRefreshCw className="size-4" aria-hidden />
          {t.syncNow}
        </Button>
      </Card.Header>
      <Card.Content className="flex flex-col gap-3 text-sm">
        <FormAlert error={error} />
        {source.last_synced_at && (
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1">
            <dt className="text-muted">{t.lastSync}</dt>
            <dd>{formatDateTime(source.last_synced_at, { locale, timeZone })}</dd>
            {source.last_commit_sha && (
              <>
                <dt className="text-muted">{t.commit}</dt>
                <dd>
                  <a
                    className="font-mono underline-offset-2 hover:underline"
                    href={`https://github.com/${source.repo_full_name}/commit/${source.last_commit_sha}`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {source.last_commit_sha.slice(0, 7)}
                  </a>
                </dd>
              </>
            )}
          </dl>
        )}
        {failedMessage && (
          <div className="rounded-lg border border-danger/40 p-3">
            <p className="font-medium">{t.lastError}</p>
            <p>{failedMessage}</p>
            <p className="text-muted">{t.unchangedNote}</p>
          </div>
        )}
        {lastRun && lastRun.status === "ok" && (
          <p className="flex flex-wrap gap-x-3 text-muted">
            {STAT_ORDER.filter((k) => (lastRun.stats[k] ?? 0) > 0).map((k) => (
              <span key={k}>
                <span className="font-medium text-foreground">{lastRun.stats[k]}</span>{" "}
                {t.stats[k]}
              </span>
            ))}
          </p>
        )}
        {lastRun && lastRun.warnings.length > 0 && (
          <div>
            <p className="font-medium">{t.warnings}</p>
            <ul className="list-disc pl-5 text-muted">
              {lastRun.warnings.slice(0, 20).map((w, i) => (
                <li key={i}>
                  {t.warningCodes[w.code]
                    ? fill(
                        t.warningCodes[w.code],
                        Object.fromEntries(
                          Object.entries(w.details).map(([k, v]) => [k, String(v)]),
                        ),
                      )
                    : w.message}
                </li>
              ))}
              {lastRun.warnings.length > 20 && (
                <li>{fill(t.moreChanges, { count: String(lastRun.warnings.length - 20) })}</li>
              )}
            </ul>
          </div>
        )}
      </Card.Content>
    </Card>
  );
}

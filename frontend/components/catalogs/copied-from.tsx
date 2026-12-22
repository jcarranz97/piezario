import { Card } from "@heroui/react";

import { SyncWarnings } from "@/components/sync/sync-warnings";
import { getServerI18n } from "@/i18n/server";
import { formatDateTime } from "@/lib/format";
import type { CatalogImport } from "@/lib/types";

/** Which repository a hosted catalog started from, and when (FR-324). */
export async function CopiedFrom({ from }: { from: CatalogImport }) {
  const { dict, locale, timeZone } = await getServerI18n();
  const t = dict.imports;
  const { run } = from;
  const repo = `https://github.com/${from.repo_full_name}`;
  return (
    <Card>
      <Card.Header>
        <Card.Title>{t.copiedFrom} GitHub</Card.Title>
        <Card.Description>{t.copiedNote}</Card.Description>
      </Card.Header>
      <Card.Content className="flex flex-col gap-3 text-sm">
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1">
          <dt className="text-muted">{dict.sync.repoUrl}</dt>
          <dd className="min-w-0 break-words">
            <a className="underline-offset-2 hover:underline" href={repo} target="_blank" rel="noreferrer">
              {from.repo_full_name}
            </a>{" "}
            <span className="text-muted">
              ({[from.branch, from.subdirectory].filter(Boolean).join(" / ")})
            </span>
          </dd>
          <dt className="text-muted">{t.brought}</dt>
          <dd>{from.parts.map((p) => t.parts[p]).join(", ")}</dd>
          {run.finished_at && (
            <>
              <dt className="text-muted">{t.when}</dt>
              <dd>{formatDateTime(run.finished_at, { locale, timeZone })}</dd>
            </>
          )}
          {run.commit_sha && (
            <>
              <dt className="text-muted">{dict.sync.commit}</dt>
              <dd>
                <a
                  className="font-mono underline-offset-2 hover:underline"
                  href={`${repo}/commit/${run.commit_sha}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  {run.commit_sha.slice(0, 7)}
                </a>
              </dd>
            </>
          )}
        </dl>
        <SyncWarnings warnings={run.warnings} />
      </Card.Content>
    </Card>
  );
}

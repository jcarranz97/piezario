"use client";

import { Button, Card, Chip } from "@heroui/react";
import Link from "next/link";
import { useState, useTransition } from "react";

import { resolveMoveAction } from "@/actions/sources.action";
import { FormAlert } from "@/components/ui/form-alert";
import { fill } from "@/i18n/format";
import { useI18n } from "@/i18n/provider";
import type { Catalog, SyncChange } from "@/lib/types";
import { projectUrl } from "@/lib/urls";

const SHOWN = 60;

function PendingMove({ change, catalog }: { change: SyncChange; catalog: Catalog }) {
  const { dict } = useI18n();
  const t = dict.sync;
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const decide = (decision: "confirm" | "reject") =>
    startTransition(async () => {
      const result = await resolveMoveAction(change.id, catalog.slug, decision);
      setError(result.error);
    });
  const percent = Math.round(Number(change.match_confidence ?? 0) * 100);
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-separator p-3">
      <p className="font-mono text-sm">
        {change.previous_path} → {change.new_path}
      </p>
      <p className="text-xs text-muted">{fill(t.similarity, { percent: String(percent) })}</p>
      <FormAlert error={error} />
      <div className="flex gap-2">
        <Button size="sm" isDisabled={pending} onPress={() => decide("confirm")}>
          {t.confirmMove}
        </Button>
        <Button
          size="sm"
          variant="tertiary"
          isDisabled={pending}
          onPress={() => decide("reject")}
        >
          {t.rejectMove}
        </Button>
      </div>
    </li>
  );
}

export function SyncReviewList({
  catalog,
  awaiting,
  changes,
}: {
  catalog: Catalog;
  awaiting: SyncChange[];
  changes: SyncChange[];
}) {
  const { dict } = useI18n();
  const t = dict.sync;
  return (
    <>
      {awaiting.length > 0 && (
        <Card className="border border-warning/50">
          <Card.Header>
            <Card.Title>{t.review}</Card.Title>
            <Card.Description>{t.reviewIntro}</Card.Description>
          </Card.Header>
          <Card.Content>
            <ul className="flex flex-col gap-2">
              {awaiting.map((c) => (
                <PendingMove key={c.id} change={c} catalog={catalog} />
              ))}
            </ul>
          </Card.Content>
        </Card>
      )}
      <Card>
        <Card.Header>
          <Card.Title>{t.changes}</Card.Title>
        </Card.Header>
        <Card.Content>
          {changes.length === 0 ? (
            <p className="text-sm text-muted">{t.noChanges}</p>
          ) : (
            <ul className="flex flex-col gap-1 text-sm">
              {changes.slice(0, SHOWN).map((c) => {
                const path = c.new_path ?? c.previous_path ?? "";
                return (
                  <li key={c.id} className="flex items-start gap-2">
                    <Chip size="sm" variant="soft" className="shrink-0">
                      {t.kinds[c.kind]}
                    </Chip>
                    {c.kind === "removed" ? (
                      <span className="min-w-0 break-all font-mono text-muted line-through">{path}</span>
                    ) : (
                      <Link
                        href={projectUrl(catalog.slug, path)}
                        className="min-w-0 break-all font-mono hover:underline"
                      >
                        {c.kind === "moved" ? `${c.previous_path} → ${path}` : path}
                      </Link>
                    )}
                  </li>
                );
              })}
              {changes.length > SHOWN && (
                <li className="text-muted">
                  {fill(t.moreChanges, { count: String(changes.length - SHOWN) })}
                </li>
              )}
            </ul>
          )}
        </Card.Content>
      </Card>
    </>
  );
}

"use client";

import { Button, Card, Chip } from "@heroui/react";
import { LuDownload } from "react-icons/lu";

import { resolveDiffAction } from "@/actions/inventory.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { InventoryDiff, InventoryReview } from "@/lib/types";

import { useSave } from "./fields";

/** A snapshot value as one short line. */
function show(value: unknown, none: string): string {
  if (value === null || value === undefined || value === "") return none;
  if (Array.isArray(value)) {
    return value
      .map((v) =>
        v && typeof v === "object"
          ? Object.values(v)
              .filter((x) => x !== null && x !== "")
              .join(" ")
          : String(v),
      )
      .join(" · ");
  }
  if (typeof value === "object") {
    const o = value as Record<string, unknown>;
    if ("hash" in o) return String(o.hash).slice(0, 10);
    return Object.entries(o)
      .map(([k, v]) => `${k} ${v}`)
      .join(" · ");
  }
  return String(value);
}

/**
 * Where catalog.yaml and the web disagree (FR-291), each with its two
 * choices, and the file to commit that settles them all (FR-292).
 */
export function InventoryDifferences({
  catalogId,
  slug,
  review,
}: {
  catalogId: string;
  slug: string;
  review: InventoryReview;
}) {
  const { dict } = useI18n();
  const t = dict.inventory.differences;
  const { pending, error, run } = useSave();

  const label = (d: InventoryDiff) => {
    const section = t.sections[d.section];
    const field = d.field ? (t.fields[d.field] ?? d.field) : "";
    return [section, d.item_key, field].filter(Boolean).join(" › ");
  };

  return (
    <Card>
      <Card.Header className="flex flex-row flex-wrap items-start justify-between gap-2">
        <div>
          <Card.Title>{t.title}</Card.Title>
          <Card.Description>{t.intro}</Card.Description>
        </div>
        {review.seeded && (
          <a
            href={`/api/catalogs/${catalogId}/inventory/catalog.yaml`}
            download="catalog.yaml"
            className="inline-flex items-center gap-1.5 rounded-lg border border-separator px-3 py-1.5 text-sm hover:border-accent"
          >
            <LuDownload className="size-4" aria-hidden />
            {t.download}
          </a>
        )}
      </Card.Header>
      <Card.Content className="flex flex-col gap-3">
        <FormAlert error={error} />
        {!review.compared ? (
          <p className="text-sm text-muted">{review.seeded ? t.noFile : t.notSeeded}</p>
        ) : review.differences.length === 0 ? (
          <p className="text-sm text-muted">{t.none}</p>
        ) : (
          <ul className="flex flex-col divide-y divide-separator">
            {review.differences.map((d) => (
              <li key={d.id} className="flex flex-col gap-2 py-3">
                <div className="min-w-0 flex-1 text-sm">
                  <p className="flex flex-wrap items-center gap-2 font-medium">
                    {label(d)}
                    <Chip size="sm" variant="soft">
                      {t.kinds[d.kind]}
                    </Chip>
                    {d.kept && (
                      <Chip size="sm" variant="tertiary">
                        {t.kept}
                      </Chip>
                    )}
                  </p>
                  {d.kind === "changed" && (
                    <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 text-xs">
                      <dt className="text-muted">{t.file}</dt>
                      <dd className="truncate">{show(d.file_value, t.empty)}</dd>
                      <dt className="text-muted">{t.web}</dt>
                      <dd className="truncate">{show(d.web_value, t.empty)}</dd>
                    </dl>
                  )}
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    isDisabled={pending}
                    onPress={() => run(() => resolveDiffAction(slug, d.id, "take-file"))}
                  >
                    {d.kind === "only_in_web" ? t.removeFromWeb : t.takeFile}
                  </Button>
                  {!d.kept && (
                    <Button
                      size="sm"
                      variant="tertiary"
                      isDisabled={pending}
                      onPress={() => run(() => resolveDiffAction(slug, d.id, "keep-web"))}
                    >
                      {t.keepWeb}
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
        {review.differences.length > 0 && <p className="text-xs text-muted">{t.commitHint}</p>}
      </Card.Content>
    </Card>
  );
}

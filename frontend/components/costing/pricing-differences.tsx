"use client";

import { Button, Card } from "@heroui/react";
import Link from "next/link";

import { setPricingAction } from "@/actions/costing.action";
import { useSave } from "@/components/inventory/fields";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { PricingDifference } from "@/lib/types";
import { projectUrl } from "@/lib/urls";

function pct(value: string | null): string {
  return value === null ? "—" : `${Number(value)}%`;
}

/** Projects priced on the web differently from their README (FR-142). */
export function PricingDifferences({ slug, differences }: { slug: string; differences: PricingDifference[] }) {
  const { dict } = useI18n();
  const t = dict.costing;
  const { pending, error, run } = useSave();
  if (differences.length === 0) return null;
  const ids = [...new Set(differences.map((d) => d.project_id))];

  return (
    <Card>
      <Card.Header>
        <Card.Title>{t.differencesTitle}</Card.Title>
        <Card.Description>{t.differencesIntro}</Card.Description>
      </Card.Header>
      <Card.Content className="flex flex-col gap-3">
        <FormAlert error={error} />
        <ul className="flex flex-col divide-y divide-separator">
          {ids.map((id) => {
            const rows = differences.filter((d) => d.project_id === id);
            return (
              <li key={id} className="flex flex-col gap-2 py-3 text-sm">
                <Link href={projectUrl(slug, rows[0].path)} className="font-medium hover:text-accent">
                  {rows[0].title} <span className="font-normal text-muted">· {rows[0].path}</span>
                </Link>
                <dl className="grid grid-cols-[auto_auto_auto] gap-x-3 text-xs">
                  {rows.map((d) => (
                    <div key={d.field} className="contents">
                      <dt className="text-muted">{t.fields[d.field]}</dt>
                      <dd>
                        {t.readme} {pct(d.readme_value)}
                      </dd>
                      <dd>
                        {t.web} {pct(d.web_value)}
                      </dd>
                    </div>
                  ))}
                </dl>
                <Button
                  size="sm"
                  variant="secondary"
                  className="self-start"
                  isDisabled={pending}
                  onPress={() => run(() => setPricingAction(id, { reset: true }))}
                >
                  {t.useReadme}
                </Button>
              </li>
            );
          })}
        </ul>
      </Card.Content>
    </Card>
  );
}

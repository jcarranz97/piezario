import { Alert } from "@heroui/react";
import { buttonVariants } from "@heroui/styles";
import Link from "next/link";

import { getServerI18n } from "@/i18n/server";
import type { ProjectDetail } from "@/lib/types";
import { projectUrl } from "@/lib/urls";

import { RestoreButton } from "./change-actions";
import { ReleaseButton } from "./release-button";

/** Said on every page that is not what everybody uses. */
export async function TryingBand({
  slug,
  catalogId,
  project: p,
}: {
  slug: string;
  catalogId: string;
  project: ProjectDetail;
}) {
  const { dict } = await getServerI18n();
  const t = dict.changes;
  const older = p.released_change !== null && p.change !== null && p.change < p.released_change;
  const title = (older ? t.seeingOlder : t.seeingTrial).replace("{n}", String(p.change));
  const body = p.released_change === null ? t.neverReleased : older ? t.olderBody : t.trialBody;
  return (
    <Alert status="warning">
      <Alert.Indicator />
      <Alert.Content>
        <Alert.Title>{title}</Alert.Title>
        <Alert.Description>{body}</Alert.Description>
        <div className="mt-2 flex flex-wrap gap-2">
          <ReleaseButton slug={slug} catalogId={catalogId} project={p} />
          {!p.editable && p.change !== null && (
            <RestoreButton slug={slug} projectId={p.origin_id} path={p.path} number={p.change} />
          )}
          {p.released_change !== null && (
            <Link href={projectUrl(slug, p.path)} className={buttonVariants({ variant: "tertiary", size: "sm" })}>
              {t.backToReleased.replace("{n}", String(p.release))}
            </Link>
          )}
        </div>
      </Alert.Content>
    </Alert>
  );
}

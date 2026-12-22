"use client";

import { Button, Spinner } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { LuGithub } from "react-icons/lu";

import { importRepoAction } from "@/actions/sources.action";
import { RepoFields } from "@/components/catalogs/repo-fields";
import { FormAlert } from "@/components/ui/form-alert";
import { fill } from "@/i18n/format";
import { useI18n } from "@/i18n/provider";
import type { Catalog, CatalogImport } from "@/lib/types";
import { useFormAction } from "@/lib/use-form-action";

/** The copy on its way, with a quiet refresh until it is done. */
export function ImportRunning({ repo }: { repo: string }) {
  const { dict } = useI18n();
  const t = dict.imports;
  const router = useRouter();
  useEffect(() => {
    const timer = setInterval(() => router.refresh(), 3000);
    return () => clearInterval(timer);
  }, [router]);
  return (
    <div className="flex flex-col items-center gap-3" role="status">
      <Spinner />
      <p className="font-medium">{fill(t.running, { repo })}</p>
      <p className="max-w-md text-sm text-muted">{t.runningBody}</p>
    </div>
  );
}

/**
 * Fill an empty hosted catalog from a repository, once (FR-324): offered
 * behind a button, or open with the reason after a failure. For owners.
 */
export function ImportPanel({ catalog, last }: { catalog: Catalog; last: CatalogImport | null }) {
  const { dict } = useI18n();
  const t = dict.imports;
  const [open, setOpen] = useState(last !== null);
  const [state, action, pending] = useFormAction(importRepoAction);

  if (!open) {
    return (
      <Button variant="secondary" onPress={() => setOpen(true)}>
        <LuGithub className="size-4" aria-hidden />
        {t.open}
      </Button>
    );
  }
  return (
    <form
      onSubmit={action}
      className="mt-4 flex w-full max-w-lg flex-col gap-4 rounded-2xl border border-separator p-4 text-left"
    >
      <input type="hidden" name="catalog_id" value={catalog.id} />
      <input type="hidden" name="slug" value={catalog.slug} />
      <div>
        <p className="font-medium">{t.startTitle}</p>
        <p className="text-sm text-muted">{t.startIntro}</p>
      </div>
      <RepoFields last={last} />
      <FormAlert error={state.error} />
      <div className="flex justify-end gap-2">
        {!last && (
          <Button type="button" variant="tertiary" onPress={() => setOpen(false)}>
            {dict.common.cancel}
          </Button>
        )}
        <Button type="submit" isDisabled={pending}>
          {last ? t.retry : t.start}
        </Button>
      </div>
    </form>
  );
}

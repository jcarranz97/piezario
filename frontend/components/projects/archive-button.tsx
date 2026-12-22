"use client";

import { Button } from "@heroui/react";
import { useState, useTransition } from "react";
import { LuArchive, LuArchiveRestore } from "react-icons/lu";

import { archiveProjectAction } from "@/actions/projects.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";

/** Hide a project from the grid, or show it again; nothing is lost (FR-325). */
export function ArchiveButton({
  projectId,
  slug,
  archived,
  size = "md",
}: {
  projectId: string;
  slug: string;
  archived: boolean;
  size?: "sm" | "md";
}) {
  const { dict } = useI18n();
  const t = dict.project.archive;
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const Icon = archived ? LuArchiveRestore : LuArchive;
  return (
    <div className="flex flex-col items-start gap-2">
      <Button
        variant="secondary"
        size={size}
        isDisabled={pending}
        onPress={() =>
          start(async () => {
            const result = await archiveProjectAction(projectId, slug, !archived);
            setError(result?.error ?? null);
          })
        }
      >
        <Icon className="size-4" aria-hidden />
        {archived ? t.restore : t.archive}
      </Button>
      <FormAlert error={error} />
    </div>
  );
}

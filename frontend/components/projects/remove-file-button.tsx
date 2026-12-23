"use client";

import { useTransition } from "react";
import { LuTrash2 } from "react-icons/lu";

import { deleteFileAction } from "@/actions/files.action";
import { useI18n } from "@/i18n/provider";
import { useShowChange } from "@/lib/use-change";

/** Remove an uploaded file; repository files have no such button. */
export function RemoveFileButton({ fileId, name }: { fileId: string; name: string }) {
  const { dict } = useI18n();
  const t = dict.project;
  const show = useShowChange();
  const [pending, start] = useTransition();
  return (
    <button
      type="button"
      disabled={pending}
      aria-label={`${t.remove} ${name}`}
      title={t.remove}
      className="rounded-md p-1.5 text-muted hover:bg-default hover:text-danger disabled:opacity-50"
      onClick={() => {
        if (!window.confirm(t.removeConfirm.replace("{name}", name))) return;
        start(async () => {
          const result = await deleteFileAction(fileId);
          if (!result.ok) window.alert(result.error);
          show(result.change);
        });
      }}
    >
      <LuTrash2 className="size-4" aria-hidden />
    </button>
  );
}

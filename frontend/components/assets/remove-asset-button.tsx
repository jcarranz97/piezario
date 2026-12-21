"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { LuTrash2 } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";

/** Remove a font, icon or file added on the server (FR-296). */
export function RemoveAssetButton({ assetId, name }: { assetId: string; name: string }) {
  const { dict } = useI18n();
  const t = dict.assets;
  const router = useRouter();
  const [pending, start] = useTransition();
  return (
    <button
      type="button"
      disabled={pending}
      aria-label={`${t.remove} ${name}`}
      title={t.remove}
      className="rounded-md p-1 text-muted hover:bg-default hover:text-danger disabled:opacity-50"
      onClick={() => {
        if (!window.confirm(t.removeConfirm.replace("{name}", name))) return;
        start(async () => {
          const res = await fetch(`/api/assets/${assetId}`, { method: "DELETE" });
          if (!res.ok) {
            const body = await res.json().catch(() => null);
            const code = body?.error?.code as string | undefined;
            window.alert((code && dict.errors.codes[code]) || body?.error?.message || dict.errors.generic);
          }
          router.refresh();
        });
      }}
    >
      <LuTrash2 className="size-3.5" aria-hidden />
    </button>
  );
}

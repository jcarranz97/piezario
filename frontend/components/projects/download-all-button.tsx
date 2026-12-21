"use client";

import { Button } from "@heroui/react";
import { useState } from "react";
import { LuDownload } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import { formatBytes } from "@/lib/urls";

/** Ask for a signed archive link, then let the browser follow it (FR-171). */
export function DownloadAllButton({
  projectId,
  totalBytes,
  label,
}: {
  projectId: string;
  totalBytes: number;
  label?: string;
}) {
  const { dict } = useI18n();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function download() {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(`/api/projects/${projectId}/archive`, { method: "POST" });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        const code = body?.error?.code as string | undefined;
        setError((code && dict.errors.codes[code]) ?? dict.errors.generic);
        return;
      }
      window.location.assign(body.url as string);
    } catch {
      setError(dict.errors.unreachable);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-1">
      <Button size="sm" variant="secondary" isPending={busy} onPress={download} className="self-start">
        <LuDownload className="size-4" aria-hidden />
        {label ?? dict.project.downloadAll} · {formatBytes(totalBytes)}
      </Button>
      {error && <p className="text-xs text-danger">{error}</p>}
    </div>
  );
}

"use client";

import { Button } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { LuUpload } from "react-icons/lu";

import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { InventoryImported } from "@/lib/types";

/** A hosted catalog's way in: upload its catalog.yaml (FR-126). */
export function ImportYamlButton({ catalogId }: { catalogId: string }) {
  const { dict } = useI18n();
  const t = dict.inventory.differences;
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ error?: string; success?: string }>({});

  async function send(file: File) {
    setBusy(true);
    setMessage({});
    try {
      const res = await fetch(`/api/catalogs/${catalogId}/inventory/import`, {
        method: "POST",
        body: await file.text(),
      });
      const body = await res.json().catch(() => null);
      if (res.ok) {
        const result = body as InventoryImported;
        setMessage({
          success: result.imported ? t.imported : t.compared.replace("{count}", String(result.differences)),
        });
        router.refresh();
      } else {
        const code = body?.error?.code as string | undefined;
        setMessage({
          error: (code && dict.errors.codes[code]) || body?.error?.message || dict.errors.generic,
        });
      }
    } catch {
      setMessage({ error: dict.errors.unreachable });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <input
        ref={input}
        type="file"
        accept=".yaml,.yml"
        className="hidden"
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) void send(file);
        }}
      />
      <Button variant="secondary" className="self-start" isDisabled={busy} onPress={() => input.current?.click()}>
        <LuUpload className="size-4" aria-hidden />
        {t.upload}
      </Button>
      <FormAlert error={message.error} success={message.success} />
    </div>
  );
}

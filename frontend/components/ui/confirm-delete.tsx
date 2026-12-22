"use client";

import { AlertDialog, Button } from "@heroui/react";
import { type ReactNode, useState } from "react";
import { LuTrash2 } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";

/**
 * A trash button that asks first, then deletes ``url`` for good.
 *
 * Something already gone, by somebody else's hand, counts as deleted.
 */
export function ConfirmDelete({
  label,
  title,
  url,
  onDeleted,
  className,
  children,
}: {
  label: string;
  title: string;
  url: string;
  onDeleted: () => void;
  className?: string;
  /** What will be lost. */
  children: ReactNode;
}) {
  const { dict } = useI18n();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(url, { method: "DELETE" });
      if (!r.ok && r.status !== 404) {
        throw new Error((await r.json().catch(() => null))?.error?.message ?? `HTTP ${r.status}`);
      }
      setOpen(false);
      onDeleted();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <AlertDialog isOpen={open} onOpenChange={setOpen}>
      <Button size="sm" variant="ghost" isIconOnly aria-label={label} className={className}>
        <LuTrash2 className="size-3.5" aria-hidden />
      </Button>
      <AlertDialog.Backdrop>
        <AlertDialog.Container>
          <AlertDialog.Dialog className="sm:max-w-[420px]">
            <AlertDialog.Header>
              <AlertDialog.Icon status="danger" />
              <AlertDialog.Heading>{title}</AlertDialog.Heading>
            </AlertDialog.Header>
            <AlertDialog.Body className="flex flex-col gap-2">
              {children}
              {error && <p className="text-danger">{error}</p>}
            </AlertDialog.Body>
            <AlertDialog.Footer>
              <Button slot="close" variant="tertiary" isDisabled={busy}>
                {dict.common.cancel}
              </Button>
              <Button variant="danger" onPress={remove} isPending={busy}>
                {dict.common.delete}
              </Button>
            </AlertDialog.Footer>
          </AlertDialog.Dialog>
        </AlertDialog.Container>
      </AlertDialog.Backdrop>
    </AlertDialog>
  );
}

"use client";

import { AlertDialog, Button, TextArea, TextField } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { LuDownload, LuPencil, LuPin, LuPinOff, LuUndo2 } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import type { Change, DownloadLink } from "@/lib/types";
import { projectUrl } from "@/lib/urls";
import { callChanges } from "@/lib/changes";

/** Go back to a change, whole or one of its files. Makes a new one. */
export function RestoreButton({
  slug,
  projectId,
  path: projectPath,
  number,
  file: path,
}: {
  slug: string;
  projectId: string;
  /** Where the project is, to go and see the change this makes. */
  path: string;
  number: number;
  file?: string;
}) {
  const { dict } = useI18n();
  const t = dict.changes;
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function restore() {
    setBusy(true);
    setError(null);
    try {
      const made = await callChanges<Change>(
        `projects/${projectId}/changes/${number}/restore`,
        "POST",
        dict.errors.codes,
        path ? { paths: [path] } : {},
      );
      setOpen(false);
      router.push(projectUrl(slug, projectPath, made.number));
      router.refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AlertDialog isOpen={open} onOpenChange={setOpen}>
      <Button
        size="sm"
        variant={path ? "ghost" : "secondary"}
        isIconOnly={!!path}
        aria-label={path ? `${t.restoreFile}: ${path}` : undefined}
      >
        <LuUndo2 className="size-4" aria-hidden /> {path ? null : t.restore}
      </Button>
      <AlertDialog.Backdrop>
        <AlertDialog.Container>
          <AlertDialog.Dialog className="sm:max-w-[440px]">
            <AlertDialog.Header>
              <AlertDialog.Icon status="warning" />
              <AlertDialog.Heading>
                {(path ? t.restoreFileTitle : t.restoreTitle).replace("{n}", String(number))}
              </AlertDialog.Heading>
            </AlertDialog.Header>
            <AlertDialog.Body className="flex flex-col gap-2">
              {path && <p className="break-all font-mono text-sm">{path}</p>}
              <p>{t.restoreBody}</p>
              {error && <p className="text-danger">{error}</p>}
            </AlertDialog.Body>
            <AlertDialog.Footer>
              <Button slot="close" variant="tertiary" isDisabled={busy}>
                {dict.common.cancel}
              </Button>
              <Button onPress={restore} isPending={busy}>
                {path ? t.restoreFile : t.restore}
              </Button>
            </AlertDialog.Footer>
          </AlertDialog.Dialog>
        </AlertDialog.Container>
      </AlertDialog.Backdrop>
    </AlertDialog>
  );
}

/** Its description, whether to keep it, and all of it as a zip. */
export function ChangeTools({ projectId, change: v, whole }: { projectId: string; change: Change; whole: boolean }) {
  const { dict } = useI18n();
  const t = dict.changes;
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(v.message);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const url = `projects/${projectId}/changes/${v.number}`;

  async function attempt(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const change = (body: object) =>
    attempt(async () => {
      await callChanges(url, "PATCH", dict.errors.codes, body);
      setEditing(false);
      router.refresh();
    });

  return (
    <div className="flex flex-col gap-2">
      {editing ? (
        <form
          className="flex flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            change({ message: text });
          }}
        >
          <TextField aria-label={t.description} value={text} onChange={setText}>
            <TextArea rows={3} maxLength={4000} />
          </TextField>
          <div className="flex gap-2">
            <Button type="submit" size="sm" isPending={busy}>
              {dict.common.save}
            </Button>
            <Button size="sm" variant="tertiary" onPress={() => setEditing(false)}>
              {dict.common.cancel}
            </Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" onPress={() => setEditing(true)}>
            <LuPencil className="size-4" aria-hidden /> {t.describe}
          </Button>
          <Button size="sm" variant="secondary" isDisabled={busy} onPress={() => change({ kept: !v.kept })}>
            {v.kept ? <LuPinOff className="size-4" aria-hidden /> : <LuPin className="size-4" aria-hidden />}
            {v.kept ? t.unkeep : t.keep}
          </Button>
          {whole && (
            <Button
              size="sm"
              variant="secondary"
              isDisabled={busy}
              onPress={() =>
                attempt(async () => {
                  const link = await callChanges<DownloadLink>(`${url}/archive/link`, "POST", dict.errors.codes);
                  window.location.assign(link.url);
                })
              }
            >
              <LuDownload className="size-4" aria-hidden /> {t.downloadAll}
            </Button>
          )}
        </div>
      )}
      {error && <p className="text-sm text-danger">{error}</p>}
    </div>
  );
}

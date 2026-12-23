"use client";

import { Button, Label, Modal, Spinner, TextArea, TextField } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { LuRocket, LuTriangleAlert } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import { callChanges } from "@/lib/changes";
import type { ReleasePreview } from "@/lib/types";
import { projectUrl } from "@/lib/urls";

import { changeTitle } from "./change-summary";

type Target = { origin_id: string; path: string; change: number | null; released_change: number | null };

/** Make a change the one everybody uses, seeing first what goes with it. */
export function ReleaseButton({
  slug,
  catalogId,
  project,
  variant = "primary",
}: {
  slug: string;
  catalogId: string;
  project: Target;
  variant?: "primary" | "secondary";
}) {
  const { dict } = useI18n();
  const t = dict.changes;
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" variant={variant} onPress={() => setOpen(true)}>
        <LuRocket className="size-4" aria-hidden /> {t.release}
      </Button>
      <Modal isOpen={open} onOpenChange={setOpen}>
        <Modal.Backdrop>
          <Modal.Container>
            <Modal.Dialog className="sm:max-w-[520px]">
              <Modal.CloseTrigger />
              {open && <Form slug={slug} catalogId={catalogId} project={project} onClose={() => setOpen(false)} />}
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal>
    </>
  );
}

function Form({
  slug,
  catalogId,
  project: p,
  onClose,
}: {
  slug: string;
  catalogId: string;
  project: Target;
  onClose: () => void;
}) {
  const { dict } = useI18n();
  const t = dict.changes;
  const router = useRouter();
  const [seen, setSeen] = useState<ReleasePreview | null>(null);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    callChanges<ReleasePreview>(
      `projects/${p.origin_id}/release-preview?change=${p.change}`,
      "GET",
      dict.errors.codes,
    )
      .then((r) => live && setSeen(r))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [dict, p.origin_id, p.change]);

  const back = p.released_change !== null && p.change !== null && p.change < p.released_change;

  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          await callChanges(`catalogs/${catalogId}/release`, "POST", dict.errors.codes, {
            projects: [{ project_id: p.origin_id, change: p.change }],
            notes,
          });
          onClose();
          router.push(projectUrl(slug, p.path));
          router.refresh();
        } catch (x) {
          setError((x as Error).message);
        } finally {
          setBusy(false);
        }
      }}
    >
      <Modal.Header>
        <Modal.Heading>
          {t.releaseTitle.replace("{v}", seen ? `v${seen.release}` : "").replace("{n}", String(p.change))}
        </Modal.Heading>
      </Modal.Header>
      <Modal.Body className="flex flex-col gap-4">
        <p className="text-sm">{t.releaseBody}</p>
        {!seen && !error && <Spinner />}
        {seen && (
          <div className="flex flex-col gap-1">
            <h3 className="text-xs font-medium text-muted">
              {(back ? t.takesBack : t.brings).replace("{n}", String(seen.changes.length))}
            </h3>
            <ul className="flex max-h-48 flex-col gap-1 overflow-y-auto text-sm">
              {seen.changes.map((c) => (
                <li key={c.number} className="flex gap-2">
                  <span className="w-10 shrink-0 tabular-nums text-muted">#{c.number}</span>
                  <span className="min-w-0">
                    <span className="block truncate">{changeTitle(c, dict)}</span>
                    {c.author && <span className="text-xs text-muted">{c.author}</span>}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {seen && seen.unreleased_neighbours.length > 0 && (
          <div className="flex gap-2 text-sm text-warning">
            <LuTriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
            <p>{t.neighbours.replace("{paths}", seen.unreleased_neighbours.map((n) => n.path).join(", "))}</p>
          </div>
        )}
        <TextField value={notes} onChange={setNotes}>
          <Label>{t.notes}</Label>
          <TextArea rows={3} maxLength={4000} placeholder={t.notesHint} />
        </TextField>
        {error && <p className="text-sm text-danger">{error}</p>}
      </Modal.Body>
      <Modal.Footer>
        <Button variant="tertiary" onPress={onClose}>
          {dict.common.cancel}
        </Button>
        <Button type="submit" isPending={busy} isDisabled={!seen}>
          {t.release}
        </Button>
      </Modal.Footer>
    </form>
  );
}

"use client";

import { Button, Card, Chip, TextArea, TextField } from "@heroui/react";
import Link from "next/link";
import { useState } from "react";
import { LuCheck, LuFolderInput, LuMessageSquare, LuPrinter, LuUndo2, LuX } from "react-icons/lu";

import { ConfirmDelete } from "@/components/ui/confirm-delete";
import { EditName } from "@/components/ui/edit-name";
import { useI18n } from "@/i18n/provider";
import { formatDate, formatDateTime } from "@/lib/format";
import type { SliceJob } from "@/lib/types";

import { duration } from "./plate-stats";

/** A card inside another: a line around it instead of a shadow. */
export const INNER_CARD = "border border-separator shadow-none";

/** "Printed 3 times", or nothing when it never was. */
export function PrintedBadge({ prints }: { prints: number }) {
  const { dict } = useI18n();
  const t = dict.lab.past;
  if (prints === 0) return null;
  return (
    <Chip size="sm" variant="soft" color="success">
      <LuPrinter className="size-3" aria-hidden />
      {prints === 1 ? t.printedOnce : t.printed.replace("{n}", String(prints))}
    </Chip>
  );
}

/** How often the open slice was printed, and what was said about it. */
export function SliceNotes({ job, onChange }: { job: SliceJob; onChange: (job: SliceJob) => void }) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.lab.past;
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function send(method: "POST" | "DELETE", path: string, body?: object): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(`/api/slicing/slices/${job.id}/${path}`, {
        method,
        headers: body ? { "content-type": "application/json" } : undefined,
        body: body ? JSON.stringify(body) : undefined,
      });
      const reply = await r.json().catch(() => null);
      if (!r.ok) throw new Error(reply?.error?.message ?? `HTTP ${r.status}`);
      onChange(reply as SliceJob);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3 border-t border-separator pt-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" isDisabled={busy} onPress={() => send("POST", "prints")}>
          <LuPrinter className="size-3.5" aria-hidden /> {t.addPrint}
        </Button>
        {job.prints > 0 ? (
          <>
            <PrintedBadge prints={job.prints} />
            <Button
              size="sm"
              variant="ghost"
              isIconOnly
              isDisabled={busy}
              aria-label={t.undoPrint}
              onPress={() => send("DELETE", "prints/latest")}
            >
              <LuUndo2 className="size-3.5" aria-hidden />
            </Button>
          </>
        ) : (
          <span className="text-xs text-muted">{t.neverPrinted}</span>
        )}
      </div>
      {job.last_printed_at && (
        <p className="-mt-1 text-xs text-muted">
          {t.lastPrinted.replace("{when}", formatDate(job.last_printed_at, { locale, timeZone }))}
        </p>
      )}
      {job.comments.length > 0 && (
        <ul className="flex flex-col gap-2" aria-label={t.comments}>
          {job.comments.map((c) => (
            <li key={c.id} className="rounded-lg bg-default px-3 py-2 text-sm">
              <div className="flex items-start gap-2">
                <p className="min-w-0 flex-1 whitespace-pre-wrap break-words">{c.body}</p>
                {c.mine && (
                  <button
                    type="button"
                    disabled={busy}
                    aria-label={t.removeComment}
                    title={t.removeComment}
                    onClick={() => send("DELETE", `comments/${c.id}`)}
                    className="text-muted hover:text-foreground"
                  >
                    <LuX className="size-3.5" aria-hidden />
                  </button>
                )}
              </div>
              <p className="text-xs text-muted">
                {[c.author, formatDate(c.created_at, { locale, timeZone })].filter(Boolean).join(" · ")}
              </p>
            </li>
          ))}
        </ul>
      )}
      <form
        className="flex flex-col gap-2"
        onSubmit={async (e) => {
          e.preventDefault();
          if (text.trim() && (await send("POST", "comments", { body: text }))) setText("");
        }}
      >
        <TextField aria-label={t.comments} value={text} onChange={setText}>
          <TextArea rows={2} placeholder={t.commentHint} maxLength={2000} />
        </TextField>
        {text.trim() && (
          <Button type="submit" size="sm" variant="secondary" className="self-start" isDisabled={busy}>
            {t.addComment}
          </Button>
        )}
      </form>
      {error && <p className="text-xs text-danger">{error}</p>}
    </div>
  );
}

/** The process settings a slice was made with instead of its preset's. */
export function SliceChanges({ job }: { job: SliceJob }) {
  const { dict } = useI18n();
  const t = dict.lab.settings;
  if (job.changes.length === 0) return null;
  return (
    <ul className="flex flex-col gap-0.5 text-xs">
      {job.changes.map((c) => (
        <li key={c.label}>
          {c.label}: <span className="font-medium">{c.value}</span>
          {c.used !== null && <span className="text-warning"> · {t.notUsed.replace("{used}", c.used)}</span>}
        </li>
      ))}
    </ul>
  );
}

/** Deletes a slice for good, once confirmed. */
function DeleteSlice({ job, onDeleted }: { job: SliceJob; onDeleted: () => void }) {
  const { dict } = useI18n();
  const t = dict.lab.past;
  const printed = job.prints === 1 ? t.printedOnce : t.printed.replace("{n}", String(job.prints));
  return (
    <ConfirmDelete
      label={`${t.remove}: ${job.presets.process.name}`}
      title={t.removeTitle}
      urls={[`/api/slicing/slices/${job.id}`]}
      onDeleted={onDeleted}
      className="absolute right-1 top-1"
    >
      <p className="font-medium">{job.name ?? job.presets.process.name}</p>
      {job.prints > 0 && <p>{t.removePrinted.replace("{printed}", printed.toLowerCase())}</p>}
      <p>{t.removeBody}</p>
    </ConfirmDelete>
  );
}

/** Keeps a slice as one of its project's files, over an older one if told. */
export function SaveSlice({
  job,
  projectHref,
  onChange,
}: {
  job: SliceJob;
  projectHref: string | null;
  onChange: (job: SliceJob) => void;
}) {
  const { dict } = useI18n();
  const t = dict.lab.past;
  const [busy, setBusy] = useState(false);
  const [exists, setExists] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(replace: boolean) {
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(`/api/slicing/slices/${job.id}/save`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ replace }),
      });
      const reply = await r.json().catch(() => null);
      if (r.status === 409 && reply?.error?.code === "SLICE_SAVE_EXISTS") {
        setExists(true);
        return;
      }
      if (!r.ok) throw new Error(reply?.error?.message ?? `HTTP ${r.status}`);
      setExists(false);
      onChange(reply as SliceJob);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (job.saved_as) {
    return (
      <div className="flex flex-col gap-1 text-xs text-muted">
        <p className="flex items-center gap-1.5">
          <LuCheck className="size-3.5 shrink-0 text-success" aria-hidden /> {t.savedAs.replace("{path}", job.saved_as)}
        </p>
        {projectHref && (
          <p>
            {t.nowPriced}{" "}
            <Link href={projectHref} className="font-medium text-accent hover:underline">
              {t.seeProject}
            </Link>
          </p>
        )}
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-2 text-xs">
      {exists ? (
        <>
          <p>{t.saveExists}</p>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" isPending={busy} onPress={() => save(true)}>
              {t.saveReplace}
            </Button>
            <Button size="sm" variant="ghost" isDisabled={busy} onPress={() => setExists(false)}>
              {dict.common.cancel}
            </Button>
          </div>
        </>
      ) : (
        <Button size="sm" variant="secondary" className="self-start" isPending={busy} onPress={() => save(false)}>
          <LuFolderInput className="size-3.5" aria-hidden /> {t.save}
        </Button>
      )}
      {error && <p className="text-danger">{error}</p>}
    </div>
  );
}

/** The slices made of a file before, the most printed first. */
export function SliceHistory({
  history,
  openId,
  onOpen,
  onDeleted,
  onNamed,
}: {
  history: SliceJob[];
  openId: string | null;
  onOpen: (job: SliceJob) => void;
  onDeleted: (id: string) => void;
  onNamed: (job: SliceJob) => void;
}) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.lab;
  if (history.length === 0) return null;
  return (
    <Card className={INNER_CARD}>
      <Card.Header>
        <Card.Title className="text-sm">{t.history}</Card.Title>
      </Card.Header>
      <Card.Content>
        <ul className="flex flex-col gap-1">
          {history.map((h, i) => (
            <li
              key={h.id}
              className={`relative rounded-md hover:bg-default ${h.id === openId ? "bg-default" : ""}`}
            >
              <EditName
                name={h.name}
                url={`/api/slicing/slices/${h.id}`}
                onSaved={onNamed}
                className="px-2 pt-1.5 pr-10 text-sm"
              />
              <button
                type="button"
                onClick={() => onOpen(h)}
                aria-pressed={h.id === openId}
                className="flex w-full flex-col gap-0.5 rounded-md py-1.5 pl-2 pr-9 text-left text-sm"
              >
                <span className="font-medium">{h.presets.process.name}</span>
                <span className="text-xs text-muted">
                  {[...new Set(h.presets.filaments.map((f) => f.spool?.name ?? f.name))].join(", ")}
                </span>
                {h.changes.length > 0 && (
                  <span className="line-clamp-2 text-xs">{h.changes.map((c) => `${c.label}: ${c.value}`).join(" · ")}</span>
                )}
                <span className="text-xs text-muted">
                  {[
                    formatDateTime(h.created_at, { locale, timeZone }),
                    h.status === "done" ? null : t.status[h.status],
                    h.summary?.seconds != null ? duration(h.summary.seconds) : null,
                    h.summary?.grams != null ? `${h.summary.grams.toFixed(1)} g` : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                {(h.prints > 0 || h.comments.length > 0) && (
                  <span className="mt-0.5 flex flex-wrap items-center gap-1.5">
                    <PrintedBadge prints={h.prints} />
                    {i === 0 && h.prints > 0 && (
                      <Chip size="sm" variant="soft">
                        {t.past.recommended}
                      </Chip>
                    )}
                  </span>
                )}
                {h.comments.slice(-2).map((c) => (
                  <span key={c.id} className="flex items-start gap-1.5 text-xs">
                    <LuMessageSquare className="mt-0.5 size-3 shrink-0 text-muted" aria-hidden />
                    <span className="line-clamp-2">{c.body}</span>
                  </span>
                ))}
              </button>
              {h.status !== "queued" && h.status !== "running" && (
                <DeleteSlice job={h} onDeleted={() => onDeleted(h.id)} />
              )}
            </li>
          ))}
        </ul>
      </Card.Content>
    </Card>
  );
}

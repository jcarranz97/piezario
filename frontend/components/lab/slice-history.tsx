"use client";

import { Button, Card, Chip, TextArea, TextField } from "@heroui/react";
import { useState } from "react";
import { LuMessageSquare, LuPrinter, LuUndo2, LuX } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import { formatDate } from "@/lib/format";
import type { SliceJob } from "@/lib/types";

import { duration } from "./plate-stats";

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

/** The slices made of a file before, the most printed first. */
export function SliceHistory({
  history,
  openId,
  onOpen,
}: {
  history: SliceJob[];
  openId: string | null;
  onOpen: (job: SliceJob) => void;
}) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.lab;
  if (history.length === 0) return null;
  return (
    <Card>
      <Card.Header>
        <Card.Title className="text-sm">{t.history}</Card.Title>
      </Card.Header>
      <Card.Content>
        <ul className="flex flex-col gap-1">
          {history.map((h, i) => (
            <li key={h.id}>
              <button
                type="button"
                onClick={() => onOpen(h)}
                aria-pressed={h.id === openId}
                className={`flex w-full flex-col gap-0.5 rounded-md px-2 py-1.5 text-left text-sm hover:bg-default ${
                  h.id === openId ? "bg-default" : ""
                }`}
              >
                <span className="font-medium">{h.presets.process.name}</span>
                <span className="text-xs text-muted">
                  {[...new Set(h.presets.filaments.map((f) => f.name))].join(", ")}
                </span>
                <span className="text-xs text-muted">
                  {[
                    formatDate(h.created_at, { locale, timeZone }),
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
            </li>
          ))}
        </ul>
      </Card.Content>
    </Card>
  );
}

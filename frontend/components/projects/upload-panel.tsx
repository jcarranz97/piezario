"use client";

import { Button, Description, Input, Label, TextField } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useCallback, useRef, useState } from "react";
import { LuCircleAlert, LuCircleCheck, LuUpload, LuX } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import type { Upload } from "@/lib/types";
import { formatBytes } from "@/lib/urls";

type Phase = "queued" | "sending" | "processing" | "done" | "failed" | "cancelled";

type Item = {
  key: string;
  file: File;
  folder: string;
  phase: Phase;
  sent: number;
  resumed: boolean;
  error: string | null;
  result: Upload["result"] | null;
};

type ApiFailure = { code: string; message: string; details: Record<string, unknown> };

class UploadError extends Error {
  constructor(public failure: ApiFailure) {
    super(failure.message);
  }
}

const RETRIES = 5;
// Not crypto.randomUUID: it only exists on HTTPS, and the LAN site is HTTP.
let nextKey = 0;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function call(url: string, init: RequestInit): Promise<Upload> {
  const res = await fetch(url, init);
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const err = body?.error as ApiFailure | undefined;
    throw new UploadError(err ?? { code: "HTTP_ERROR", message: res.statusText, details: {} });
  }
  return body as Upload;
}

/**
 * Drop zone and queue for a project's uploads (FR-052, FR-054). Files go
 * one at a time, in chunks; a dropped chunk is retried, and dropping the
 * same file again after a reload resumes where the server stands.
 */
export function UploadPanel({ projectId, github }: { projectId: string; github: boolean }) {
  const { dict } = useI18n();
  const t = dict.project.upload;
  const router = useRouter();
  const [items, setItems] = useState<Item[]>([]);
  const [folder, setFolder] = useState("");
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const running = useRef(false);
  const queue = useRef<Item[]>([]);
  const aborts = useRef(new Map<string, AbortController>());
  const uploadIds = useRef(new Map<string, string>());

  const patch = useCallback((key: string, change: Partial<Item>) => {
    setItems((list) => list.map((i) => (i.key === key ? { ...i, ...change } : i)));
  }, []);

  const message = useCallback(
    (error: unknown) =>
      error instanceof UploadError
        ? (dict.errors.codes[error.failure.code] ?? error.failure.message)
        : dict.errors.unreachable,
    [dict],
  );

  const send = useCallback(
    async (item: Item) => {
      const abort = new AbortController();
      aborts.current.set(item.key, abort);
      patch(item.key, { phase: "sending", error: null });
      let upload = await call(`/api/projects/${projectId}/uploads`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          filename: item.file.name,
          size_bytes: item.file.size,
          target_dir: item.folder,
        }),
        signal: abort.signal,
      });
      uploadIds.current.set(item.key, upload.id);
      patch(item.key, { sent: upload.received_bytes, resumed: upload.received_bytes > 0 });
      let failures = 0;
      while (upload.status === "receiving") {
        const offset = upload.received_bytes;
        const chunk = item.file.slice(offset, offset + upload.chunk_bytes);
        try {
          upload = await call(`/api/uploads/${upload.id}`, {
            method: "PUT",
            headers: { "upload-offset": String(offset), "content-type": "application/octet-stream" },
            body: chunk,
            signal: abort.signal,
          });
          failures = 0;
        } catch (error) {
          if (abort.signal.aborted) throw error;
          if (error instanceof UploadError && error.failure.code === "UPLOAD_OFFSET_MISMATCH") {
            upload = { ...upload, received_bytes: Number(error.failure.details.received_bytes) };
          } else if (error instanceof UploadError || ++failures > RETRIES) {
            throw error;
          } else {
            await sleep(1000 * 2 ** failures);
          }
        }
        patch(item.key, { sent: upload.received_bytes });
      }
      patch(item.key, { phase: "processing" });
      while (upload.status === "processing") {
        await sleep(1000);
        upload = await call(`/api/uploads/${upload.id}`, { method: "GET", signal: abort.signal });
      }
      if (upload.status === "done") {
        patch(item.key, { phase: "done", result: upload.result });
      } else {
        patch(item.key, {
          phase: "failed",
          error: dict.errors.codes[upload.error_code ?? ""] ?? upload.error ?? dict.errors.generic,
        });
      }
    },
    [dict, patch, projectId],
  );

  const drain = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    let changed = false;
    while (queue.current.length) {
      const item = queue.current.shift()!;
      try {
        await send(item);
        changed = true;
      } catch (error) {
        const cancelled = aborts.current.get(item.key)?.signal.aborted;
        patch(item.key, cancelled ? { phase: "cancelled" } : { phase: "failed", error: message(error) });
      }
    }
    running.current = false;
    if (changed) router.refresh();
  }, [message, patch, router, send]);

  const add = useCallback(
    (files: FileList | null) => {
      if (!files?.length) return;
      const target = folder.trim();
      const added = Array.from(files).map<Item>((file) => ({
        key: String(++nextKey),
        file,
        folder: target,
        phase: "queued",
        sent: 0,
        resumed: false,
        error: null,
        result: null,
      }));
      setItems((list) => [...list, ...added]);
      queue.current.push(...added);
      void drain();
    },
    [drain, folder],
  );

  const cancel = (item: Item) => {
    queue.current = queue.current.filter((q) => q.key !== item.key);
    aborts.current.get(item.key)?.abort();
    const id = uploadIds.current.get(item.key);
    if (id) void fetch(`/api/uploads/${id}`, { method: "DELETE" });
    patch(item.key, { phase: "cancelled" });
  };

  const retry = (item: Item) => {
    patch(item.key, { phase: "queued", error: null });
    queue.current.push(item);
    void drain();
  };

  const finished = items.some((i) => ["done", "cancelled"].includes(i.phase));

  return (
    <div className="flex flex-col gap-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          add(e.dataTransfer.files);
        }}
        className={`flex flex-col items-center gap-1 rounded-lg border-2 border-dashed px-4 py-5 text-center text-sm transition-colors ${over ? "border-accent bg-accent/5" : "border-separator"}`}
      >
        <LuUpload className="size-5 text-muted" aria-hidden />
        <p>
          {t.drop}{" "}
          <button type="button" className="font-medium underline" onClick={() => input.current?.click()}>
            {t.browse}
          </button>
        </p>
        <p className="text-xs text-muted">{github ? t.hintGithub : t.hintHosted}</p>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          onChange={(e) => {
            add(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      <TextField value={folder} onChange={setFolder}>
        <Label>{t.folder}</Label>
        <Input placeholder="out" autoComplete="off" />
        <Description>{t.folderHelp}</Description>
      </TextField>

      {items.length > 0 && (
        <ul className="flex flex-col gap-2">
          {items.map((item) => {
            const pct = item.file.size ? Math.floor((item.sent / item.file.size) * 100) : 100;
            const busy = item.phase === "queued" || item.phase === "sending" || item.phase === "processing";
            const label =
              item.phase === "sending"
                ? `${t.sending} ${pct}%${item.resumed ? ` · ${t.resumed}` : ""}`
                : item.phase === "processing"
                  ? t.processing
                  : item.phase === "done"
                    ? t.done
                    : item.phase === "failed"
                      ? t.failed
                      : item.phase === "cancelled"
                        ? t.cancel
                        : "";
            return (
              <li key={item.key} className="flex flex-col gap-1 text-sm">
                <div className="flex items-center gap-2">
                  {item.phase === "done" ? (
                    <LuCircleCheck className="size-4 shrink-0 text-success" aria-hidden />
                  ) : item.phase === "failed" ? (
                    <LuCircleAlert className="size-4 shrink-0 text-danger" aria-hidden />
                  ) : null}
                  <span className="min-w-0 flex-1 truncate" title={item.file.name}>
                    {item.folder ? `${item.folder}/` : ""}
                    {item.file.name}
                  </span>
                  <span className="shrink-0 text-xs text-muted">{formatBytes(item.file.size)}</span>
                  {busy && (
                    <button type="button" aria-label={t.cancel} title={t.cancel} onClick={() => cancel(item)}>
                      <LuX className="size-4 text-muted hover:text-foreground" />
                    </button>
                  )}
                </div>
                {(item.phase === "sending" || item.phase === "processing") && (
                  <div className="h-1.5 overflow-hidden rounded-full bg-default">
                    <div
                      className={`h-full bg-accent transition-[width] ${item.phase === "processing" ? "animate-pulse" : ""}`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                )}
                <span className="text-xs text-muted">{label}</span>
                {item.error && (
                  <span className="flex items-center gap-2 text-xs text-danger">
                    {item.error}
                    <button type="button" className="underline" onClick={() => retry(item)}>
                      {t.retry}
                    </button>
                  </span>
                )}
                {item.result?.replaced?.length ? (
                  <span className="text-xs text-muted">
                    {t.replaced.replace("{names}", item.result.replaced.join(", "))}
                  </span>
                ) : null}
                {item.result?.skipped?.length ? (
                  <span className="text-xs text-warning">
                    {t.skipped.replace("{names}", item.result.skipped.join(", "))}
                  </span>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
      {finished && (
        <Button
          size="sm"
          variant="ghost"
          className="self-start"
          onPress={() => setItems((list) => list.filter((i) => !["done", "cancelled"].includes(i.phase)))}
        >
          {t.clear}
        </Button>
      )}
    </div>
  );
}

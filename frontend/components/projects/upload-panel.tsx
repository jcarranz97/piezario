"use client";

import { Button, Description, Input, Label, TextField } from "@heroui/react";
import { useCallback, useRef, useState } from "react";
import { LuCircleAlert, LuCircleCheck, LuUpload, LuX } from "react-icons/lu";

import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";

import { useI18n } from "@/i18n/provider";
import { useShowChange } from "@/lib/use-change";
import { formatDate } from "@/lib/format";
import type { Upload, UploadCheck } from "@/lib/types";
import { formatBytes } from "@/lib/urls";

type Phase =
  | "queued"
  | "hashing"
  | "confirm" // same path, different bytes: waiting for Replace or Skip
  | "sending"
  | "processing"
  | "done"
  | "unchanged" // same path, same bytes: never sent
  | "skipped"
  | "failed"
  | "cancelled";

type Item = {
  key: string;
  file: File;
  folder: string;
  phase: Phase;
  sent: number;
  resumed: boolean;
  error: string | null;
  result: Upload["result"] | null;
  sha256: string | null;
  check: UploadCheck | null;
  confirmed: boolean;
};

type ApiFailure = { code: string; message: string; details: Record<string, unknown> };

class UploadError extends Error {
  constructor(public failure: ApiFailure) {
    super(failure.message);
  }
}

const RETRIES = 5;
const HASH_CHUNK = 8 * 1024 * 1024;

/**
 * The file's sha256, read in slices so a large file neither fills
 * memory nor freezes the page. Not crypto.subtle: it needs HTTPS.
 */
async function hashFile(file: File, progress: (done: number) => void, signal: AbortSignal) {
  const hash = sha256.create();
  for (let offset = 0; offset < file.size; offset += HASH_CHUNK) {
    if (signal.aborted) throw new DOMException("Aborted", "AbortError");
    hash.update(new Uint8Array(await file.slice(offset, offset + HASH_CHUNK).arrayBuffer()));
    progress(Math.min(offset + HASH_CHUNK, file.size));
  }
  return bytesToHex(hash.digest());
}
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
  const { dict, locale, timeZone } = useI18n();
  const t = dict.project.upload;
  const show = useShowChange();
  const made = useRef<number | null>(null);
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
    async (item: Item): Promise<boolean> => {
      const abort = new AbortController();
      aborts.current.set(item.key, abort);
      let digest = item.sha256;
      if (!digest) {
        patch(item.key, { phase: "hashing", error: null, sent: 0 });
        digest = await hashFile(item.file, (n) => patch(item.key, { sent: n }), abort.signal);
        item.sha256 = digest;
        patch(item.key, { sha256: digest });
      }
      // A zip's contents are compared when it unpacks; a single file is
      // compared now, before a byte of it is sent.
      if (!item.confirmed && !item.file.name.toLowerCase().endsWith(".zip")) {
        const res = await fetch(`/api/projects/${projectId}/uploads/check`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            files: [{ filename: item.file.name, target_dir: item.folder, sha256: digest }],
          }),
          signal: abort.signal,
        });
        const body = await res.json().catch(() => null);
        if (!res.ok) {
          throw new UploadError(body?.error ?? { code: "HTTP_ERROR", message: res.statusText, details: {} });
        }
        const check = (body as UploadCheck[])[0];
        if (check.status === "identical") {
          patch(item.key, { phase: "unchanged", check });
          return false;
        }
        if (check.status === "replaces") {
          patch(item.key, { phase: "confirm", check });
          return false;
        }
      }
      patch(item.key, { phase: "sending", error: null, sent: 0 });
      let upload = await call(`/api/projects/${projectId}/uploads`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          filename: item.file.name,
          size_bytes: item.file.size,
          target_dir: item.folder,
          sha256: digest,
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
        const nothingNew = !upload.result.files?.length && !!upload.result.unchanged?.length;
        patch(item.key, { phase: nothingNew ? "unchanged" : "done", result: upload.result });
        made.current = upload.result.change ?? null;
      } else {
        patch(item.key, {
          phase: "failed",
          error: dict.errors.codes[upload.error_code ?? ""] ?? upload.error ?? dict.errors.generic,
        });
      }
      return upload.status === "done";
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
        if (await send(item)) changed = true;
      } catch (error) {
        const cancelled = aborts.current.get(item.key)?.signal.aborted;
        patch(item.key, cancelled ? { phase: "cancelled" } : { phase: "failed", error: message(error) });
      }
    }
    running.current = false;
    if (changed) show(made.current);
  }, [message, patch, send, show]);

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
        sha256: null,
        check: null,
        confirmed: false,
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

  const replace = (item: Item) => {
    const next = { ...item, phase: "queued" as const, confirmed: true };
    patch(item.key, { phase: "queued", confirmed: true });
    queue.current.push(next);
    void drain();
  };

  const retry = (item: Item) => {
    patch(item.key, { phase: "queued", error: null });
    queue.current.push(item);
    void drain();
  };

  const FINISHED = ["done", "cancelled", "unchanged", "skipped"];
  const finished = items.some((i) => FINISHED.includes(i.phase));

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
            const busy = ["queued", "hashing", "sending", "processing"].includes(item.phase);
            const labels: Partial<Record<Phase, string>> = {
              hashing: `${t.hashing} ${pct}%`,
              sending: `${t.sending} ${pct}%${item.resumed ? ` · ${t.resumed}` : ""}`,
              processing: t.processing,
              done: t.done,
              unchanged: t.unchanged,
              skipped: t.skippedByYou,
              failed: t.failed,
              cancelled: t.cancel,
            };
            const label = labels[item.phase] ?? "";
            const check = item.check;
            const warning =
              item.phase === "confirm" && check
                ? (check.existing_origin === "github" ? t.replacesRepository : t.replacesUpload)
                    .replace("{name}", check.rel_path)
                    .replace("{size}", formatBytes(check.existing_size_bytes ?? 0))
                    .replace(
                      "{date}",
                      check.existing_updated_at
                        ? formatDate(check.existing_updated_at, { locale, timeZone })
                        : "",
                    )
                : null;
            return (
              <li key={item.key} className="flex flex-col gap-1 text-sm">
                <div className="flex items-center gap-2">
                  {item.phase === "done" || item.phase === "unchanged" ? (
                    <LuCircleCheck className="size-4 shrink-0 text-success" aria-hidden />
                  ) : item.phase === "failed" || item.phase === "confirm" ? (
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
                {(item.phase === "hashing" || item.phase === "sending" || item.phase === "processing") && (
                  <div className="h-1.5 overflow-hidden rounded-full bg-default">
                    <div
                      className={`h-full bg-accent transition-[width] ${item.phase === "processing" ? "animate-pulse" : ""}`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                )}
                {label && <span className="text-xs text-muted">{label}</span>}
                {warning && (
                  <div className="flex flex-col gap-2 rounded-md border border-warning/40 bg-warning/10 p-2 text-xs">
                    <span>{warning}</span>
                    <div className="flex gap-2">
                      <Button size="sm" variant="danger" onPress={() => replace(item)}>
                        {t.replace}
                      </Button>
                      <Button size="sm" variant="ghost" onPress={() => patch(item.key, { phase: "skipped" })}>
                        {t.skip}
                      </Button>
                    </div>
                  </div>
                )}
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
                {item.result?.unchanged?.length && item.result.files?.length ? (
                  <span className="text-xs text-muted">
                    {t.unchangedInZip.replace("{names}", item.result.unchanged.join(", "))}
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
          onPress={() => setItems((list) => list.filter((i) => !FINISHED.includes(i.phase)))}
        >
          {t.clear}
        </Button>
      )}
    </div>
  );
}

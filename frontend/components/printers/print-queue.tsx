"use client";

import { AlertDialog, Button, Chip, Spinner } from "@heroui/react";
import Link from "next/link";
import { type ReactNode, useEffect, useState } from "react";
import { LuArrowDown, LuArrowUp, LuPause, LuPlay, LuX } from "react-icons/lu";

import { duration } from "@/components/lab/plate-stats";
import { useI18n } from "@/i18n/provider";
import { formatDateTime } from "@/lib/format";
import { callPrinters } from "@/lib/printers-api";
import type { Printer, PrintJob } from "@/lib/types";
import { labUrl, projectUrl } from "@/lib/urls";

/** A button that asks before doing something to a printer. */
function Asked({
  label,
  title,
  body,
  yes,
  no,
  variant,
  icon,
  isDisabled,
  onYes,
}: {
  label: string;
  title: string;
  body: string;
  yes: string;
  no: string;
  variant: "primary" | "danger";
  icon?: ReactNode;
  isDisabled?: boolean;
  onYes: () => void;
}) {
  return (
    <AlertDialog>
      <Button size="sm" variant={variant === "danger" ? "secondary" : "primary"} isDisabled={isDisabled}>
        {icon} {label}
      </Button>
      <AlertDialog.Backdrop>
        <AlertDialog.Container>
          <AlertDialog.Dialog className="sm:max-w-[420px]">
            <AlertDialog.Header>
              <AlertDialog.Icon status={variant === "danger" ? "danger" : "warning"} />
              <AlertDialog.Heading>{title}</AlertDialog.Heading>
            </AlertDialog.Header>
            <AlertDialog.Body>
              <p>{body}</p>
            </AlertDialog.Body>
            <AlertDialog.Footer>
              <Button slot="close" variant="tertiary">
                {no}
              </Button>
              <Button slot="close" variant={variant} onPress={onYes}>
                {yes}
              </Button>
            </AlertDialog.Footer>
          </AlertDialog.Dialog>
        </AlertDialog.Container>
      </AlertDialog.Backdrop>
    </AlertDialog>
  );
}

/** Where a print leads: its slice in the Lab, or else its project. */
function whereTo(j: PrintJob, slug: string): { href: string | null; inLab: boolean } {
  if (j.file_kind && j.file_id && j.slice_id) {
    return { href: labUrl(slug, j.file_kind, j.file_id, { id: j.slice_id, plate: j.plate }), inLab: true };
  }
  return { href: j.project_path !== null ? projectUrl(slug, j.project_path) : null, inLab: false };
}

const PICTURE = "shrink-0 rounded-lg bg-default object-contain";

/** What a print looks like; nothing when it has no picture. */
function PrintPicture({ job: j, slug, className }: { job: PrintJob; slug: string; className: string }) {
  if (!j.has_picture) return null;
  const { href } = whereTo(j, slug);
  // eslint-disable-next-line @next/next/no-img-element -- behind the session, and small
  const image = <img src={`/api/printers/print-jobs/${j.id}/picture`} alt="" className={`${PICTURE} ${className}`} />;
  // The name beside it is the same link, for those who do not see this one.
  return href ? (
    <Link href={href} tabIndex={-1} aria-hidden className="shrink-0">
      {image}
    </Link>
  ) : (
    image
  );
}

/** What a printer is printing: its picture and its name, sent from here or not. */
export function NowPrinting({ printer: p, slug, children }: { printer: Printer; slug: string; children: ReactNode }) {
  const file = p.status?.job ?? null;
  // By its name on the printer: what is printing may be somebody else's.
  const job = p.jobs.find((j) => j.status !== "queued" && j.filename === file) ?? null;
  return (
    <div className="flex items-start gap-3">
      {job ? (
        <PrintPicture job={job} slug={slug} className="size-20" />
      ) : (
        p.has_picture && (
          // eslint-disable-next-line @next/next/no-img-element -- behind the session, and small
          <img
            src={`/api/printers/printers/${p.id}/picture?of=${encodeURIComponent(file ?? "")}`}
            alt=""
            className={`${PICTURE} size-20`}
          />
        )
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div>
          {job && (
            <p className="truncate text-sm font-medium">
              <PrintName job={job} slug={slug} />
            </p>
          )}
          <p className={`truncate ${job ? "text-xs text-muted" : "text-sm font-medium"}`} title={file ?? undefined}>
            {file}
          </p>
        </div>
        {children}
      </div>
    </div>
  );
}

/** A print's name, leading to its slice in the Lab, or else to its project. */
function PrintName({ job: j, slug }: { job: PrintJob; slug: string }) {
  const { dict } = useI18n();
  const t = dict.printing;
  const { href, inLab } = whereTo(j, slug);
  if (!href) return <span title={j.name}>{j.name}</span>;
  return (
    <Link href={href} title={inLab ? t.openInLab : t.openProject} className="text-accent hover:underline">
      {j.name}
    </Link>
  );
}

/** What a printer prints for the catalog, what waits, and what it printed. */
export function PrintQueue({ printer, slug, onChange }: { printer: Printer; slug: string; onChange: () => void }) {
  const { dict } = useI18n();
  const t = dict.printing;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const running = printer.jobs.find((j) => j.status !== "queued") ?? null;
  const waiting = printer.jobs.filter((j) => j.status === "queued");
  const free = printer.state === "idle" || printer.state === "finished";

  async function act(path: string, body?: object) {
    setBusy(true);
    setError(null);
    try {
      await callPrinters(path, "POST", body);
      onChange();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const still = busy || Boolean(running?.command);

  return (
    <div className="flex flex-col gap-4 border-t border-separator pt-4">
      {running && (
        <div className="flex flex-wrap items-center gap-2">
          {running.status === "uploading" ? (
            <span className="flex items-center gap-2 text-sm">
              <Spinner size="sm" /> {t.bedStarting}
            </span>
          ) : (
            <>
              {running.status === "printing" ? (
                <Button size="sm" variant="secondary" isDisabled={still} onPress={() => act(`print-jobs/${running.id}/pause`)}>
                  <LuPause className="size-3.5" aria-hidden /> {t.pause}
                </Button>
              ) : (
                <Button size="sm" variant="primary" isDisabled={still} onPress={() => act(`print-jobs/${running.id}/resume`)}>
                  <LuPlay className="size-3.5" aria-hidden /> {t.resume}
                </Button>
              )}
              <Asked
                label={t.cancel}
                title={t.cancelTitle}
                body={t.cancelBody}
                yes={t.cancel}
                no={t.keep}
                variant="danger"
                icon={<LuX className="size-3.5" aria-hidden />}
                isDisabled={still}
                onYes={() => act(`print-jobs/${running.id}/cancel`)}
              />
              {running.command && <span className="text-xs text-muted">{t.asked[running.command]}</span>}
            </>
          )}
          {running.error && <p className="w-full text-sm text-danger">{running.error}</p>}
        </div>
      )}
      {waiting.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-medium">{t.next}</h3>
          <ol className="flex flex-col gap-1">
            {waiting.map((j, i) => (
              <li key={j.id} className="flex items-center gap-1 text-sm">
                <PrintPicture job={j} slug={slug} className="mr-2 size-10" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate">
                    {i + 1}. <PrintName job={j} slug={slug} />
                  </span>
                  <span className="text-xs text-muted">
                    {[
                      j.estimated_seconds != null ? duration(j.estimated_seconds) : null,
                      j.requested_by ? t.by.replace("{who}", j.requested_by) : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                  {j.error && <span className="block text-xs text-danger">{j.error}</span>}
                </span>
                {waiting.length > 1 &&
                  (["up", "down"] as const).map((direction) => (
                    <Button
                      key={direction}
                      size="sm"
                      variant="ghost"
                      isIconOnly
                      aria-label={`${t[direction]}: ${j.name}`}
                      isDisabled={busy || (direction === "up" ? i === 0 : i === waiting.length - 1)}
                      onPress={() => act(`print-jobs/${j.id}/move`, { direction })}
                    >
                      {direction === "up" ? <LuArrowUp className="size-3.5" /> : <LuArrowDown className="size-3.5" />}
                    </Button>
                  ))}
                <Button
                  size="sm"
                  variant="ghost"
                  isIconOnly
                  aria-label={`${t.takeOut}: ${j.name}`}
                  isDisabled={busy}
                  onPress={() => act(`print-jobs/${j.id}/cancel`)}
                >
                  <LuX className="size-3.5" />
                </Button>
              </li>
            ))}
          </ol>
          {!running && free && !printer.bed_clear && (
            <div className="flex flex-col items-start gap-2 rounded-lg bg-default p-3">
              <p className="text-sm font-medium">{t.bedQuestion}</p>
              <Asked
                label={t.bedStart.replace("{name}", waiting[0].name)}
                title={t.bedConfirmTitle}
                body={t.bedConfirmBody}
                yes={t.start}
                no={dict.common.cancel}
                variant="primary"
                isDisabled={busy}
                onYes={() => act(`printers/${printer.id}/bed-clear`)}
              />
            </div>
          )}
          {!running && free && printer.bed_clear && (
            <p className="flex items-center gap-2 text-sm">
              <Spinner size="sm" /> {t.bedStarting}
            </p>
          )}
          {(running || !free) && <p className="text-xs text-muted">{t.whenFree}</p>}
        </div>
      )}
      {error && <p className="text-sm text-danger">{error}</p>}
      <History printerId={printer.id} slug={slug} stamp={printer.jobs.map((j) => j.id).join()} />
    </div>
  );
}

function History({ printerId, slug, stamp }: { printerId: string; slug: string; stamp: string }) {
  const { dict } = useI18n();
  const t = dict.printing;
  const [open, setOpen] = useState(false);
  const [jobs, setJobs] = useState<PrintJob[] | null>(null);
  // Read when opened, and again whenever the queue has changed since.
  useEffect(() => {
    if (!open) return;
    let live = true;
    callPrinters<PrintJob[]>(`printers/${printerId}/history`)
      .then((all) => live && setJobs(all))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [open, stamp, printerId]);
  return (
    <details className="text-sm" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="cursor-pointer text-muted">{t.history}</summary>
      {jobs?.length === 0 && <p className="mt-2 text-muted">{t.noHistory}</p>}
      {jobs && <PastPrints jobs={jobs} slug={slug} />}
    </details>
  );
}

/** Prints that ended: how, when, and how long they took. */
export function PastPrints({ jobs, slug, withPrinter }: { jobs: PrintJob[]; slug: string; withPrinter?: boolean }) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.printing;
  return (
    <ul className="mt-2 flex flex-col gap-2 text-sm">
      {jobs.map((j) => (
        <li key={j.id} className="flex items-start gap-3">
          <PrintPicture job={j} slug={slug} className="size-10" />
          <div className="min-w-0 flex-1">
            <span className="flex items-center gap-2">
              <span className="min-w-0 truncate">
                <PrintName job={j} slug={slug} />
              </span>
              <Chip size="sm" variant="soft" color={j.status === "finished" ? "success" : j.status === "failed" ? "danger" : "default"}>
                {t.outcomes[j.status] ?? j.status}
              </Chip>
            </span>
            <span className="text-xs text-muted">
              {[
                withPrinter ? j.printer : null,
                j.finished_at ? formatDateTime(j.finished_at, { locale, timeZone }) : null,
                j.reported_seconds != null ? duration(j.reported_seconds) : null,
                j.requested_by ? t.by.replace("{who}", j.requested_by) : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
            {j.error && <span className="block text-xs text-danger">{j.error}</span>}
          </div>
        </li>
      ))}
    </ul>
  );
}

"use client";

import { Button, Checkbox, Label, Modal, Spinner } from "@heroui/react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { LuCircleX, LuPrinter, LuTriangleAlert } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import { callPrinters } from "@/lib/printers-api";
import type { Printer, PrintFinding, PrintJob, PrintSlot } from "@/lib/types";

/** Puts numbers and names into a finding's words. */
export function findingText(words: Record<string, string>, f: PrintFinding): string {
  return Object.entries(f.facts).reduce((text, [k, v]) => text.replace(`{${k}}`, v), words[f.code] ?? f.code);
}

/** Sends a sliced plate to a printer's queue; it does not start it. */
export function SendPrint({ catalogId, slug, sliceId, plate }: { catalogId: string; slug: string; sliceId: string; plate: number }) {
  const { dict } = useI18n();
  const t = dict.printing;
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="primary" onPress={() => setOpen(true)}>
        <LuPrinter className="size-4" aria-hidden /> {t.send}
      </Button>
      <Modal isOpen={open} onOpenChange={setOpen}>
        <Modal.Backdrop>
          <Modal.Container>
            <Modal.Dialog className="sm:max-w-[480px]">
              <Modal.CloseTrigger />
              {open && (
                <Form
                  key={`${sliceId}:${plate}`}
                  catalogId={catalogId}
                  slug={slug}
                  sliceId={sliceId}
                  plate={plate}
                  onClose={() => setOpen(false)}
                />
              )}
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal>
    </>
  );
}

const FIELD = "w-full rounded-lg border border-separator bg-transparent px-2 py-1.5 text-sm outline-none focus:border-accent";

function Form({
  catalogId,
  slug,
  sliceId,
  plate,
  onClose,
}: {
  catalogId: string;
  slug: string;
  sliceId: string;
  plate: number;
  onClose: () => void;
}) {
  const { dict } = useI18n();
  const t = dict.printing;
  const [printers, setPrinters] = useState<Printer[] | null>(null);
  const [printerId, setPrinterId] = useState<string | null>(null);
  const [tools, setTools] = useState<Record<number, number>>({});
  const [seen, setSeen] = useState<{ slots: PrintSlot[]; findings: PrintFinding[] } | null>(null);
  const [level, setLevel] = useState(true);
  const [timelapse, setTimelapse] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const printer = printers?.find((p) => p.id === printerId) ?? null;

  useEffect(() => {
    callPrinters<Printer[]>(`catalogs/${catalogId}/printers`)
      .then((all) => {
        setPrinters(all);
        setPrinterId(all[0]?.id ?? null);
      })
      .catch((e: Error) => setError(e.message));
  }, [catalogId]);

  // Judged again whenever the printer or a toolhead changes.
  useEffect(() => {
    if (!printerId) return;
    let live = true;
    setError(null);
    callPrinters<{ slots: PrintSlot[]; findings: PrintFinding[] }>(`printers/${printerId}/check`, "POST", {
      slice_id: sliceId,
      plate,
      tools,
    })
      .then((c) => {
        if (!live) return;
        setSeen(c);
        setAccepted(false);
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [printerId, sliceId, plate, tools]);

  const refused = seen?.findings.some((f) => f.level === "refused") ?? true;
  const warned = seen?.findings.some((f) => f.level === "warning") ?? false;

  async function send() {
    if (!seen || !printerId) return;
    setBusy(true);
    setError(null);
    try {
      await callPrinters<PrintJob>(`printers/${printerId}/jobs`, "POST", {
        slice_id: sliceId,
        plate,
        tools: Object.fromEntries(seen.slots.map((s) => [s.slot, s.tool])),
        accept_warnings: accepted,
        bed_level: level,
        timelapse,
      });
      setSent(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <>
        <Modal.Header>
          <Modal.Heading>{t.queued.replace("{name}", printer?.name ?? "")}</Modal.Heading>
        </Modal.Header>
        <Modal.Body>
          <p className="text-sm">{t.queuedHelp}</p>
        </Modal.Body>
        <Modal.Footer>
          <Link href={`/${slug}/printers`} className="text-sm font-medium text-accent hover:underline">
            {t.goPrinters}
          </Link>
        </Modal.Footer>
      </>
    );
  }
  return (
    <>
      <Modal.Header>
        <Modal.Heading>{t.sendTitle.replace("{plate}", String(plate))}</Modal.Heading>
      </Modal.Header>
      <Modal.Body className="flex flex-col gap-4">
        {!printers && !error && <Spinner />}
        {printers?.length === 0 && <p className="text-sm text-muted">{t.noPrinters}</p>}
        {printers && printers.length > 0 && (
          <label className="flex flex-col gap-1 text-xs font-medium text-muted">
            {t.printer}
            <select
              className={`${FIELD} text-foreground`}
              value={printerId ?? ""}
              onChange={(e) => {
                setPrinterId(e.target.value);
                setTools({});
                setSeen(null);
              }}
            >
              {printers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} · {dict.printers.states[p.state]}
                </option>
              ))}
            </select>
          </label>
        )}
        {seen?.slots.map((s) => (
          <label key={s.slot} className="flex flex-col gap-1 text-xs font-medium text-muted">
            <span className="flex items-center gap-1.5">
              <span
                className="size-3 rounded-full border border-separator"
                style={{ background: s.color ?? "transparent" }}
                aria-hidden
              />
              {[t.from.replace("{n}", String(s.slot)), s.type, s.grams != null ? `${s.grams.toFixed(2)} g` : null]
                .filter(Boolean)
                .join(" · ")}
            </span>
            <select
              className={`${FIELD} text-foreground`}
              value={s.tool}
              onChange={(e) =>
                setTools({ ...Object.fromEntries(seen.slots.map((x) => [x.slot, x.tool])), [s.slot]: Number(e.target.value) })
              }
            >
              {(printer?.status?.toolheads ?? []).map((h) => (
                <option key={h.tool} value={h.tool}>
                  {[
                    t.with.replace("{n}", String(h.tool)),
                    h.nozzle !== null ? `${h.nozzle} mm` : null,
                    h.filament ? h.filament.type : dict.printers.unloaded,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </option>
              ))}
            </select>
          </label>
        ))}
        {seen && seen.findings.length > 0 && (
          <ul className="flex flex-col gap-2 text-sm">
            {seen.findings.map((f, i) => (
              <li key={`${f.code}-${i}`} className={`flex items-start gap-2 ${f.level === "refused" ? "text-danger" : "text-warning"}`}>
                {f.level === "refused" ? (
                  <LuCircleX className="mt-0.5 size-4 shrink-0" aria-hidden />
                ) : (
                  <LuTriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                )}
                {findingText(t.findings, f)}
              </li>
            ))}
          </ul>
        )}
        {seen && !refused && (
          <div className="flex flex-col gap-2">
            {(
              [
                [t.level, level, setLevel],
                [t.timelapse, timelapse, setTimelapse],
                ...(warned ? [[t.anyway, accepted, setAccepted] as const] : []),
              ] as const
            ).map(([label, on, set]) => (
              <Checkbox key={label} isSelected={on} onChange={set}>
                <Checkbox.Content>
                  <Checkbox.Control>
                    <Checkbox.Indicator />
                  </Checkbox.Control>
                  <Label className="text-sm">{label}</Label>
                </Checkbox.Content>
              </Checkbox>
            ))}
          </div>
        )}
        {error && <p className="text-sm text-danger">{error}</p>}
      </Modal.Body>
      <Modal.Footer>
        <Button variant="tertiary" onPress={onClose}>
          {dict.common.cancel}
        </Button>
        <Button onPress={send} isPending={busy} isDisabled={!seen || refused || (warned && !accepted)}>
          {t.queue}
        </Button>
      </Modal.Footer>
    </>
  );
}

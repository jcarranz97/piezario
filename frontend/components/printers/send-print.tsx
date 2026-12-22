"use client";

import { Button, Checkbox, Label, Modal, Spinner } from "@heroui/react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { LuCircleX, LuPrinter, LuTriangleAlert } from "react-icons/lu";

import { duration } from "@/components/lab/plate-stats";
import { useI18n } from "@/i18n/provider";
import { callPrinters } from "@/lib/printers-api";
import type { Printer, PrintFinding, PrintJob, PrintSlot } from "@/lib/types";

/** Puts numbers and names into a finding's words. */
export function findingText(words: Record<string, string>, f: PrintFinding): string {
  return Object.entries(f.facts).reduce((text, [k, v]) => text.replace(`{${k}}`, v), words[f.code] ?? f.code);
}

type Sending = {
  catalogId: string;
  slug: string;
  sliceId: string;
  plate: number;
  /** What the plate is called, and how long it should take. */
  name: string;
  seconds: number | null;
  /** The plate drawn in the colours given for its slots. */
  picture: ((slotColors: (string | null)[]) => Promise<string>) | null;
};

/** Sends a sliced plate to a printer's queue; it does not start it. */
export function SendPrint({ catalogId, slug, sliceId, plate, name, seconds, picture }: Sending) {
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
                  name={name}
                  seconds={seconds}
                  picture={picture}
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
  name,
  seconds,
  picture,
  onClose,
}: Sending & { onClose: () => void }) {
  const { dict } = useI18n();
  const t = dict.printing;
  const [printers, setPrinters] = useState<Printer[] | null>(null);
  const [printerId, setPrinterId] = useState<string | null>(null);
  const [tools, setTools] = useState<Record<number, number>>({});
  const [seen, setSeen] = useState<{ slots: PrintSlot[]; findings: PrintFinding[] } | null>(null);
  const [level, setLevel] = useState(false);
  const [flow, setFlow] = useState(false);
  const [timelapse, setTimelapse] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const [drawn, setDrawn] = useState<string | null>(null);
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

  // One nozzle fed from slots, instead of a toolhead for each filament.
  const slots = !!printer?.status?.nozzle;
  const heads = printer?.status?.toolheads ?? [];
  const grams = seen?.slots.reduce((sum, s) => sum + (s.grams ?? 0), 0) ?? 0;
  // In the colours it will come out in, not those it was sliced with.
  const colors: (string | null)[] = [];
  for (const s of seen?.slots ?? []) {
    colors[s.slot - 1] = heads.find((h) => h.tool === s.tool)?.filament?.color ?? s.color;
  }
  const wanted = seen ? JSON.stringify(Array.from(colors, (c) => c ?? null)) : null;
  const draw = useRef(picture);
  useEffect(() => {
    if (!wanted || !draw.current) return;
    let live = true;
    draw
      .current(JSON.parse(wanted))
      .then((url) => live && setDrawn(url))
      .catch(() => undefined); // it can be sent without its picture
    return () => {
      live = false;
    };
  }, [wanted]);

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
        flow_calibrate: flow,
        timelapse,
        // Without it when it is not drawn yet.
        picture: drawn?.split(",")[1] ?? null,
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
        <div className="flex items-center gap-3">
          {drawn && (
            // eslint-disable-next-line @next/next/no-img-element -- drawn here, not a file
            <img src={drawn} alt="" className="size-20 shrink-0 rounded-lg bg-default object-contain" />
          )}
          <div className="min-w-0 text-sm">
            <p className="truncate font-medium" title={name}>
              {name}
            </p>
            <p className="text-muted">
              {[seconds != null ? duration(seconds) : null, grams > 0 ? `${grams.toFixed(2)} g` : null]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </div>
        </div>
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
          <fieldset key={s.slot} className="flex flex-col gap-1.5" aria-label={slots ? t.slots : t.tools}>
            <legend className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-muted">
              <span
                className="size-3 rounded-full border border-separator"
                style={{ background: s.color ?? "transparent" }}
                aria-hidden
              />
              {[t.from.replace("{n}", String(s.slot)), s.type, s.grams != null ? `${s.grams.toFixed(2)} g` : null]
                .filter(Boolean)
                .join(" · ")}
            </legend>
            <div className="grid grid-cols-4 gap-2">
              {heads.map((h) => {
                const fits = h.filament?.type?.toUpperCase() === s.type?.toUpperCase();
                return (
                  <label
                    key={h.tool}
                    className={`flex flex-col items-center gap-1 rounded-lg border p-2 text-xs has-focus-visible:ring-2 has-focus-visible:ring-accent ${
                      s.tool === h.tool ? "border-accent bg-accent/10" : "border-separator"
                    } ${h.filament ? "cursor-pointer" : "opacity-50"}`}
                  >
                    <input
                      type="radio"
                      className="sr-only"
                      name={`slot-${s.slot}`}
                      aria-label={`${(slots ? dict.printers.slot : t.with).replace("{n}", String(h.tool))}: ${h.filament?.type ?? dict.printers.unloaded}`}
                      checked={s.tool === h.tool}
                      disabled={!h.filament}
                      onChange={() =>
                        setTools({ ...Object.fromEntries(seen.slots.map((x) => [x.slot, x.tool])), [s.slot]: h.tool })
                      }
                    />
                    <span className="flex items-center gap-1 font-medium">
                      <span
                        className="size-4 rounded-full border border-separator"
                        style={{ background: h.filament?.color ?? "transparent" }}
                        aria-hidden
                      />
                      {h.tool}
                    </span>
                    <span className={`flex items-center gap-1 text-center ${h.filament && !fits ? "text-warning" : ""}`}>
                      {h.filament && !fits && <LuTriangleAlert className="size-3" aria-hidden />}
                      {h.filament?.type ?? dict.printers.unloaded}
                    </span>
                  </label>
                );
              })}
            </div>
          </fieldset>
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
                {findingText(slots ? { ...t.findings, ...t.slotFindings } : t.findings, f)}
              </li>
            ))}
          </ul>
        )}
        {seen && !refused && (
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-2 text-xs font-medium text-muted">{t.before}</legend>
            {(
              [
                [t.level, level, setLevel],
                [t.flow, flow, setFlow],
                [t.timelapse, timelapse, setTimelapse],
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
            <p className="text-xs text-muted">{t.beforeHelp}</p>
            {warned && (
              <Checkbox isSelected={accepted} onChange={setAccepted}>
                <Checkbox.Content>
                  <Checkbox.Control>
                    <Checkbox.Indicator />
                  </Checkbox.Control>
                  <Label className="text-sm">{t.anyway}</Label>
                </Checkbox.Content>
              </Checkbox>
            )}
          </fieldset>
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

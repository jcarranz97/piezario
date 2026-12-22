"use client";

import { Alert, Button, Card, Chip, Input, Label, ProgressBar, Spinner, TextField } from "@heroui/react";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { LuPlus, LuPrinter, LuRadar } from "react-icons/lu";

import { duration } from "@/components/lab/plate-stats";
import { ConfirmDelete } from "@/components/ui/confirm-delete";
import { useI18n } from "@/i18n/provider";
import { formatDateTime } from "@/lib/format";
import type { Printer, PrinterScan, PrinterState } from "@/lib/types";

const POLL_MS = 3000;

async function call<T>(path: string, method = "GET", body?: object): Promise<T> {
  const r = await fetch(`/api/printers/${path}`, {
    method,
    cache: "no-store",
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const reply = await r.json().catch(() => null);
  if (!r.ok) {
    const first = reply?.error?.details?.errors?.[0]?.message;
    throw new Error(first ?? reply?.error?.message ?? `HTTP ${r.status}`);
  }
  return reply as T;
}

/** The catalog's printers, asked after every few seconds while looked at. */
export function Printers({ catalogId, isOwner }: { catalogId: string; isOwner: boolean }) {
  const { dict } = useI18n();
  const t = dict.printers;
  const [printers, setPrinters] = useState<Printer[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(
    () =>
      call<Printer[]>(`catalogs/${catalogId}/printers`)
        .then((all) => {
          setPrinters(all);
          setError(null);
        })
        .catch((e: Error) => setError(e.message)),
    [catalogId],
  );

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    async function watch() {
      // A tab nobody is looking at asks for nothing.
      if (document.visibilityState === "visible") await refresh();
      if (live) timer = setTimeout(watch, POLL_MS);
    }
    watch();
    const seen = () => document.visibilityState === "visible" && refresh();
    document.addEventListener("visibilitychange", seen);
    return () => {
      live = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", seen);
    };
  }, [refresh]);

  return (
    <div className="flex flex-col gap-6">
      {error && (
        <Alert status="danger">
          <Alert.Content>
            <Alert.Description>{error}</Alert.Description>
          </Alert.Content>
        </Alert>
      )}
      {printers === null && !error && <Spinner />}
      {printers?.length === 0 && (
        <p className="text-sm text-muted">{isOwner ? t.emptyOwner : t.empty}</p>
      )}
      {printers && printers.length > 0 && (
        <ul className="grid gap-4 lg:grid-cols-2">
          {printers.map((p) => (
            <li key={p.id}>
              <PrinterCard printer={p} isOwner={isOwner} onChange={refresh} />
            </li>
          ))}
        </ul>
      )}
      {isOwner && printers && <AddPrinter catalogId={catalogId} onAdded={refresh} open={printers.length === 0} />}
    </div>
  );
}

const TONE: Record<PrinterState, "success" | "warning" | "danger" | "default" | "accent"> = {
  connecting: "default",
  idle: "success",
  printing: "accent",
  paused: "warning",
  finished: "success",
  error: "danger",
  offline: "default",
};

const degrees = (n: number | null) => (n === null ? "—" : `${Math.round(n)} °C`);

function PrinterCard({ printer: p, isOwner, onChange }: { printer: Printer; isOwner: boolean; onChange: () => void }) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.printers;
  const s = p.status;
  const here = p.state !== "offline" && p.state !== "connecting";
  const busy = p.state === "printing" || p.state === "paused";
  const percent = Math.round((s?.progress ?? 0) * 100);

  return (
    <Card className="h-full">
      <Card.Header className="flex flex-row items-start justify-between gap-3">
        <div className="min-w-0">
          <Card.Title className="flex items-center gap-2">
            <LuPrinter className="size-4 shrink-0" aria-hidden />
            <span className="truncate">{p.name}</span>
          </Card.Title>
          <Card.Description>{[p.model, p.address].filter(Boolean).join(" · ")}</Card.Description>
        </div>
        <div className="flex items-center gap-1">
          <Chip size="sm" variant="soft" color={TONE[p.state]}>
            {t.states[p.state]}
          </Chip>
          {isOwner && (
            <ConfirmDelete
              label={`${t.remove}: ${p.name}`}
              title={t.removeTitle.replace("{name}", p.name)}
              urls={[`/api/printers/printers/${p.id}`]}
              onDeleted={onChange}
            >
              <p>{t.removeBody}</p>
            </ConfirmDelete>
          )}
        </div>
      </Card.Header>
      <Card.Content className="flex flex-col gap-4">
        {!here && (
          <p className="text-sm text-muted">
            {p.contact_error ?? t.waiting}
            {p.status_at && (
              <span className="block text-xs">
                {t.lastSeen.replace("{when}", formatDateTime(p.status_at, { locale, timeZone }))}
              </span>
            )}
          </p>
        )}
        {here && s?.error && (
          <Alert status="danger">
            <Alert.Content>
              <Alert.Description>{s.error}</Alert.Description>
            </Alert.Content>
          </Alert>
        )}
        {here && busy && s && (
          <div className="flex flex-col gap-2">
            <p className="truncate text-sm font-medium" title={s.job ?? undefined}>
              {s.job}
            </p>
            <ProgressBar aria-label={t.progress} value={percent}>
              <ProgressBar.Track>
                <ProgressBar.Fill />
              </ProgressBar.Track>
            </ProgressBar>
            <p className="flex flex-wrap justify-between gap-x-4 text-xs text-muted tabular-nums">
              <span className="font-medium text-foreground">{percent}%</span>
              {s.layer != null && s.layers != null && (
                <span>{t.layer.replace("{n}", String(s.layer)).replace("{total}", String(s.layers))}</span>
              )}
              {s.remaining != null && <span>{t.remaining.replace("{time}", duration(s.remaining))}</span>}
            </p>
          </div>
        )}
        {here && s && (
          <dl className="flex flex-col gap-1.5 text-sm">
            <div className="flex justify-between gap-3">
              <dt className="text-muted">{t.bed}</dt>
              <dd className="tabular-nums">
                {degrees(s.bed.temperature)}
                {s.bed.target ? <span className="text-muted"> / {Math.round(s.bed.target)}</span> : null}
              </dd>
            </div>
            {s.toolheads.map((h) => (
              <div key={h.tool} className="flex items-center justify-between gap-3">
                <dt className={`flex min-w-0 items-center gap-2 ${h.active && busy ? "font-medium" : "text-muted"}`}>
                  <span
                    className="size-3 shrink-0 rounded-full border border-separator"
                    style={{ background: h.filament?.color ?? "transparent" }}
                    aria-hidden
                  />
                  <span className="truncate">
                    {[
                      t.toolhead.replace("{n}", String(h.tool)),
                      h.nozzle !== null ? `${h.nozzle} mm` : null,
                      h.filament ? h.filament.type : t.unloaded,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </dt>
                <dd className="shrink-0 tabular-nums">
                  {degrees(h.temperature)}
                  {h.target ? <span className="text-muted"> / {Math.round(h.target)}</span> : null}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </Card.Content>
    </Card>
  );
}

/** Finding printers on the network, or naming one by its address. */
function AddPrinter({ catalogId, onAdded, open }: { catalogId: string; onAdded: () => void; open: boolean }) {
  const { dict } = useI18n();
  const t = dict.printers;
  const [scan, setScan] = useState<PrinterScan | null>(null);
  const [address, setAddress] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const looking = scan?.status === "queued" || scan?.status === "running";

  useEffect(() => {
    if (!scan || !looking) return;
    const timer = setTimeout(() => {
      call<PrinterScan>(`printer-scans/${scan.id}`)
        .then(setScan)
        .catch((e: Error) => {
          setError(e.message);
          setScan(null);
        });
    }, 1000);
    return () => clearTimeout(timer);
  }, [scan, looking]);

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
  const add = (body: { address: string; port?: number; name?: string; api_key?: string }) =>
    attempt(async () => {
      await call(`catalogs/${catalogId}/printers`, "POST", body);
      setAddress("");
      setApiKey("");
      setScan((s) => s && { ...s, found: s.found.map((f) => (f.address === body.address ? { ...f, added: true } : f)) });
      onAdded();
    });

  return (
    <details open={open} className="max-w-2xl rounded-xl border border-separator p-4">
      <summary className="cursor-pointer font-medium">{t.add}</summary>
      <div className="mt-4 flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          <Button
            variant="secondary"
            className="self-start"
            isDisabled={looking || busy}
            onPress={() =>
              attempt(async () => setScan(await call<PrinterScan>(`catalogs/${catalogId}/printer-scans`, "POST")))
            }
          >
            {looking ? <Spinner size="sm" /> : <LuRadar className="size-4" aria-hidden />}
            {looking ? t.looking : t.look}
          </Button>
          {scan?.status === "failed" && <p className="text-sm text-danger">{scan.error}</p>}
          {scan?.status === "done" && scan.found.length === 0 && <p className="text-sm text-muted">{t.noneFound}</p>}
          {scan?.found.map((f) => (
            <div key={f.address} className="flex items-center justify-between gap-3 rounded-lg border border-separator px-3 py-2 text-sm">
              <span className="min-w-0">
                <span className="block truncate font-medium">{f.name}</span>
                <span className="text-xs text-muted">
                  {[f.model, f.address, f.nozzles.map((n) => `${n}`).join(" / ") + " mm"].join(" · ")}
                </span>
              </span>
              <Button size="sm" isDisabled={f.added || busy} onPress={() => add({ address: f.address, port: f.port, name: f.name })}>
                {f.added ? t.added : t.addThis}
              </Button>
            </div>
          ))}
        </div>
        <form
          className="flex flex-col gap-3 border-t border-separator pt-4"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            add({ address, ...(apiKey ? { api_key: apiKey } : {}) });
          }}
        >
          <p className="text-sm text-muted">{t.byAddress}</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <TextField value={address} onChange={setAddress} isRequired>
              <Label>{t.address}</Label>
              <Input inputMode="decimal" placeholder="192.168.1.50" />
            </TextField>
            <TextField value={apiKey} onChange={setApiKey} type="password">
              <Label>{t.apiKey}</Label>
              <Input autoComplete="off" />
            </TextField>
          </div>
          <Button type="submit" variant="secondary" className="self-start" isDisabled={busy || !address.trim()}>
            <LuPlus className="size-4" aria-hidden /> {t.addThis}
          </Button>
        </form>
        {error && <p className="text-sm text-danger">{error}</p>}
      </div>
    </details>
  );
}

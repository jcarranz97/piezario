"use client";

import { AlertDialog, Button, Card, Checkbox, Input, Label, TextField } from "@heroui/react";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { useI18n } from "@/i18n/provider";
import type { PurgeReport } from "@/lib/types";
import { formatBytes } from "@/lib/urls";
import { callVersions } from "@/lib/versions";

/** Free space by letting go of old versions' files (FR-331). Owners. */
export function SpaceCard({ catalogId, totalBytes }: { catalogId: string; totalBytes: number }) {
  const { dict } = useI18n();
  const t = dict.space;
  const router = useRouter();
  const [before, setBefore] = useState("");
  const [keepLast, setKeepLast] = useState("");
  const [all, setAll] = useState(false);
  const [report, setReport] = useState<PurgeReport | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // What was reported is only good for what was asked.
  const changed = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setReport(null);
  };

  async function run(plan?: string) {
    setBusy(true);
    setError(null);
    try {
      const reply = await callVersions<PurgeReport>(`catalogs/${catalogId}/purge`, "POST", dict.errors.codes, {
        before: before || null,
        keep_last: keepLast ? Number(keepLast) : null,
        all_files: all,
        plan: plan ?? null,
      });
      setReport(reply);
      setOpen(false);
      if (reply.done) router.refresh();
    } catch (e) {
      setError((e as Error).message);
      setOpen(false);
      setReport(null);
    } finally {
      setBusy(false);
    }
  }

  const numbers = (r: PurgeReport) =>
    t.found
      .replace("{versions}", String(r.versions))
      .replace("{projects}", String(r.projects.length))
      .replace("{size}", formatBytes(r.freed_bytes));

  return (
    <Card>
      <Card.Header>
        <Card.Title>{t.heading}</Card.Title>
        <Card.Description>
          {t.now.replace("{size}", formatBytes(totalBytes))} {t.help}
        </Card.Description>
      </Card.Header>
      <Card.Content className="flex flex-col gap-4">
        <form
          className="flex flex-col gap-3"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            run();
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <TextField type="date" value={before} onChange={changed(setBefore)}>
              <Label>{t.before}</Label>
              <Input />
            </TextField>
            <TextField type="number" value={keepLast} onChange={changed(setKeepLast)}>
              <Label>{t.keepLast}</Label>
              <Input min={1} max={10000} step={1} inputMode="numeric" />
            </TextField>
          </div>
          <p className="text-xs text-muted">{t.both}</p>
          <Checkbox isSelected={all} onChange={changed(setAll)}>
            <Checkbox.Content>
              <Checkbox.Control>
                <Checkbox.Indicator />
              </Checkbox.Control>
              <Label className="text-sm">{t.allFiles}</Label>
            </Checkbox.Content>
          </Checkbox>
          <Button type="submit" variant="secondary" className="self-start" isPending={busy} isDisabled={!before && !keepLast}>
            {t.look}
          </Button>
        </form>
        {error && <p className="text-sm text-danger">{error}</p>}
        {report?.done && <p className="text-sm text-success">{t.done.replace("{size}", formatBytes(report.freed_bytes))}</p>}
        {report && !report.done && report.versions === 0 && <p className="text-sm text-muted">{t.nothing}</p>}
        {report && !report.done && report.versions > 0 && (
          <div className="flex flex-col gap-3 rounded-lg border border-separator p-3 text-sm">
            <p className="font-medium">{numbers(report)}</p>
            <ul className="max-h-48 overflow-y-auto text-xs text-muted">
              {report.projects.map((p) => (
                <li key={p.project_id}>
                  {p.title}: {p.versions.map((n) => `v${n}`).join(", ")}
                </li>
              ))}
            </ul>
            <AlertDialog isOpen={open} onOpenChange={setOpen}>
              <Button variant="danger" size="sm" className="self-start">
                {t.purge}
              </Button>
              <AlertDialog.Backdrop>
                <AlertDialog.Container>
                  <AlertDialog.Dialog className="sm:max-w-[440px]">
                    <AlertDialog.Header>
                      <AlertDialog.Icon status="danger" />
                      <AlertDialog.Heading>{t.confirmTitle}</AlertDialog.Heading>
                    </AlertDialog.Header>
                    <AlertDialog.Body className="flex flex-col gap-2">
                      <p>{numbers(report)}</p>
                      <p>{t.confirmBody}</p>
                    </AlertDialog.Body>
                    <AlertDialog.Footer>
                      <Button slot="close" variant="tertiary" isDisabled={busy}>
                        {dict.common.cancel}
                      </Button>
                      <Button variant="danger" isPending={busy} onPress={() => run(report.plan)}>
                        {t.purge}
                      </Button>
                    </AlertDialog.Footer>
                  </AlertDialog.Dialog>
                </AlertDialog.Container>
              </AlertDialog.Backdrop>
            </AlertDialog>
          </div>
        )}
      </Card.Content>
    </Card>
  );
}

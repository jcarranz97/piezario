"use client";

import { ProgressBar } from "@heroui/react";
import { useEffect, useState } from "react";

import { useI18n } from "@/i18n/provider";
import type { CustomizerRun } from "@/lib/types";

/** What the Lab can slice: not a .gcode.3mf, which is already sliced. */
export const SLICEABLE = /^(?!.*\.gcode\.3mf$).*\.(3mf|stl)$/i;

/** Seconds since an ISO time, ticking while mounted. */
function useElapsed(since: string | null): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, []);
  return since ? Math.max(0, (now - Date.parse(since)) / 1000) : 0;
}

/**
 * Where a run is. The scripts report no progress of their own, so the
 * bar measures time against this project's usual run and stops short of
 * full; the stage and the script's latest output say what is happening.
 */
export function RunProgress({ run }: { run: CustomizerRun }) {
  const { dict } = useI18n();
  const t = dict.customizer;
  const elapsed = useElapsed(run.started_at ?? run.created_at);
  const expected = run.expected_seconds;
  const queued = run.status === "queued";
  const stage = queued ? "queued" : (run.stage ?? "preparing");
  const label =
    queued && run.position ? `${t.stages.queued} · ${t.queued.replace("{n}", String(run.position))}` : t.stages[stage];
  const secs = elapsed.toFixed(0);
  const timing = queued
    ? t.elapsed.replace("{s}", secs)
    : expected
      ? elapsed > expected * 1.1
        ? t.overdue.replace("{s}", secs)
        : t.elapsedOf.replace("{s}", secs).replace("{total}", expected.toFixed(0))
      : t.elapsed.replace("{s}", secs);
  const percent = !queued && expected ? Math.min(95, (elapsed / expected) * 100) : null;
  const lines = (run.log_tail ?? "")
    .split("\n")
    .map((line) => line.trimEnd())
    .filter((line) => line.trim() !== "")
    .slice(-6);
  return (
    <div className="flex flex-col gap-2">
      <ProgressBar
        aria-label={label}
        value={percent ?? undefined}
        isIndeterminate={percent === null}
        className="flex flex-col gap-1"
      >
        <div className="flex items-center justify-between gap-3 text-sm">
          <span className="font-medium">
            {label}
            {percent !== null && ` · ${percent.toFixed(0)}%`}
          </span>
          <span className="text-xs text-muted tabular-nums">{timing}</span>
        </div>
        <ProgressBar.Track>
          <ProgressBar.Fill />
        </ProgressBar.Track>
      </ProgressBar>
      {lines.length > 0 && (
        <pre className="max-h-36 overflow-auto rounded-lg border border-separator p-2 text-xs text-muted">
          {lines.join("\n")}
        </pre>
      )}
    </div>
  );
}

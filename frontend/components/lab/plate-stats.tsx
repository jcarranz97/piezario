"use client";

import { useState } from "react";
import { LuChevronDown, LuChevronUp } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import type { SliceCost, SliceJob, SlicePlate } from "@/lib/types";

/** "3 h 37 min"; seconds only when there is less than a minute. */
export function duration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const minutes = Math.round(seconds / 60);
  const h = Math.floor(minutes / 60);
  return h ? `${h} h ${minutes % 60} min` : `${minutes} min`;
}

function money(cost: SliceCost | null): string | null {
  return cost?.total != null ? `${cost.currency}${cost.total}` : null;
}

function Dot({ color }: { color: string | null }) {
  return (
    <span
      className="inline-block size-3 shrink-0 rounded-sm border border-white/30"
      style={{ background: color ?? "transparent" }}
      aria-hidden
    />
  );
}

function Row({
  label,
  value,
  strong,
  title,
}: {
  label: string;
  value: string | null;
  strong?: boolean;
  title?: string | null;
}) {
  if (value === null) return null;
  return (
    <div title={title ?? undefined} className={`flex justify-between gap-4 ${strong ? "font-semibold" : ""}`}>
      <dt className={strong ? "" : "text-white/70"}>{label}</dt>
      <dd className="tabular-nums">{value}</dd>
    </div>
  );
}

/** One plate's filament and time, over the corner of the viewer. */
export function PlateStats({ stats, slotColors }: { stats: SlicePlate; slotColors: (string | null)[] }) {
  const { dict } = useI18n();
  const t = dict.lab.stats;
  // On a phone it would cover the part, so it starts folded.
  const [open, setOpen] = useState(() => window.innerWidth >= 640);
  const { seconds, prepare_seconds: prepare } = stats;

  return (
    <div className={`${open ? "w-60" : "w-44"} rounded-lg bg-black/60 text-xs text-white backdrop-blur-sm sm:w-60`}>
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        title={open ? t.hide : t.show}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left font-semibold"
      >
        <span className="truncate">{[`${t.plate} ${stats.plate}`, ...stats.names.slice(0, 1)].join(" · ")}</span>
        {open ? <LuChevronUp className="size-4 shrink-0" /> : <LuChevronDown className="size-4 shrink-0" />}
      </button>
      {open && (
        <div className="flex flex-col gap-2 border-t border-white/20 px-3 py-2">
          <ul className="flex flex-col gap-1">
            {stats.filaments.map((f) => (
              <li key={f.slot} className="flex items-center gap-2 tabular-nums">
                <Dot color={slotColors[f.slot - 1] ?? f.color} />
                <span className="flex-1 truncate">
                  {f.slot} {f.type}
                </span>
                {f.metres != null && <span className="text-white/70">{f.metres.toFixed(2)} m</span>}
                {f.grams != null && <span className="w-16 text-right">{f.grams.toFixed(2)} g</span>}
              </li>
            ))}
          </ul>
          <dl className="flex flex-col gap-1 border-t border-white/20 pt-2">
            <Row label={t.changes} value={stats.filament_changes?.toString() ?? null} />
            <Row label={t.layers} value={stats.layers?.toString() ?? null} />
            <Row
              label={t.bed}
              value={stats.bed_temperature != null ? `${stats.bed_temperature} °C` : null}
              title={stats.bed_type}
            />
            <Row label={t.cost} value={money(stats.cost)} />
          </dl>
          <dl className="flex flex-col gap-1 border-t border-white/20 pt-2">
            <Row label={t.prepare} value={prepare != null ? duration(prepare) : null} />
            <Row
              label={t.printing}
              value={seconds != null && prepare != null ? duration(Math.max(seconds - prepare, 0)) : null}
            />
            <Row label={t.total} value={seconds != null ? duration(seconds) : null} strong />
          </dl>
        </div>
      )}
    </div>
  );
}

/** Every plate side by side, with the totals. */
export function AllPlates({
  job,
  slotColors,
  onOpen,
}: {
  job: SliceJob;
  slotColors: (string | null)[];
  onOpen: (plate: number) => void;
}) {
  const { dict } = useI18n();
  const t = dict.lab.stats;
  const cell = "px-3 py-2 text-right tabular-nums whitespace-nowrap";
  const time = (s: number | null) => (s != null ? duration(s) : "—");
  const changes = job.plates.reduce((n, p) => n + (p.filament_changes ?? 0), 0);
  const prepare = job.plates.reduce((n, p) => n + (p.prepare_seconds ?? 0), 0);

  return (
    <div className="h-[560px] overflow-auto rounded-xl border border-separator bg-[#2b2d31] p-3 text-sm text-white">
      <table className="w-full">
        <thead className="text-xs text-white/70">
          <tr>
            <th className="px-3 py-2 text-left font-medium">{t.plate}</th>
            <th className={`${cell} font-medium`}>{t.filament}</th>
            <th className={`${cell} font-medium`}>{t.changes}</th>
            <th className={`${cell} font-medium`}>{t.prepare}</th>
            <th className={`${cell} font-medium`}>{t.total}</th>
            <th className={`${cell} font-medium`}>{t.cost}</th>
          </tr>
        </thead>
        <tbody>
          {job.plates.map((p) => (
            <tr key={p.plate} className="border-t border-white/10 hover:bg-white/5">
              <td className="px-3 py-2">
                <button type="button" onClick={() => onOpen(p.plate)} className="flex items-center gap-2 text-left hover:underline">
                  <span className="text-white/70">{p.plate}</span>
                  <span>{p.names.join(", ") || `${t.plate} ${p.plate}`}</span>
                </button>
              </td>
              <td className={cell}>
                <span className="inline-flex items-center gap-1.5">
                  {p.filaments.map((f) => (
                    <Dot key={f.slot} color={slotColors[f.slot - 1] ?? f.color} />
                  ))}
                  {p.grams != null ? `${p.grams.toFixed(2)} g` : "—"}
                </span>
              </td>
              <td className={cell}>{p.filament_changes ?? "—"}</td>
              <td className={cell}>{time(p.prepare_seconds)}</td>
              <td className={cell}>{time(p.seconds)}</td>
              <td className={cell}>{money(p.cost) ?? "—"}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t border-white/30 font-semibold">
            <td className="px-3 py-2">{t.sum}</td>
            <td className={cell}>{job.summary?.grams != null ? `${job.summary.grams.toFixed(2)} g` : "—"}</td>
            <td className={cell}>{changes}</td>
            <td className={cell}>{time(prepare)}</td>
            <td className={cell}>{time(job.summary?.seconds ?? null)}</td>
            <td className={cell}>{money(job.cost) ?? "—"}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

"use client";

import { Spinner } from "@heroui/react";
import { useEffect, useState } from "react";
import { LuChartColumn } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import { loadPlate } from "@/lib/plate-paths";
import { plateThumbnail } from "@/lib/plate-thumbnail";
import type { SliceJob, SlicePlate } from "@/lib/types";

export const ALL_PLATES = "all";

/** Pictures outlive the page but not the tab; a full store is no matter. */
function remembered(key: string): string | null {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
}
function remember(key: string, picture: string) {
  try {
    sessionStorage.setItem(key, picture);
  } catch {
    // Drawn again next time.
  }
}

/** The plates as pictures of what is on them; one click shows it. */
export function PlateStrip({
  plates,
  stats,
  slotColors,
  selected,
  onSelect,
}: {
  plates: SliceJob["files"];
  stats: SlicePlate[];
  slotColors: (string | null)[];
  selected: string;
  onSelect: (id: string) => void;
}) {
  const { dict } = useI18n();
  const t = dict.lab;
  const [pictures, setPictures] = useState<Record<string, string>>({});
  const colors = JSON.stringify(slotColors);

  // One plate after another, so the open one is not kept waiting.
  useEffect(() => {
    let live = true;
    async function draw() {
      for (const p of plates) {
        const key = `plate-picture:${p.id}:${colors}`;
        let picture = remembered(key);
        if (!picture) {
          try {
            const path = await loadPlate(p.id);
            if (!live) return;
            picture = plateThumbnail(path, JSON.parse(colors));
            remember(key, picture);
          } catch {
            picture = ""; // its number still says which it is
          }
        }
        if (!live) return;
        const done = picture;
        setPictures((all) => ({ ...all, [p.id]: done }));
      }
    }
    draw();
    return () => {
      live = false;
    };
  }, [plates, colors]);

  const tile = (active: boolean) =>
    `relative grid size-[84px] shrink-0 place-items-center overflow-hidden rounded-lg border-2 bg-white/5 text-white outline-none hover:bg-white/10 focus-visible:border-white ${
      active ? "border-[#00ae42]" : "border-transparent"
    }`;

  return (
    <div className="flex shrink-0 gap-2 overflow-auto rounded-xl bg-[#2b2d31] p-2 sm:max-h-[560px] sm:flex-col sm:self-start">
      {stats.length > 0 && (
        <button
          type="button"
          onClick={() => onSelect(ALL_PLATES)}
          aria-pressed={selected === ALL_PLATES}
          className={tile(selected === ALL_PLATES)}
        >
          <span className="flex flex-col items-center gap-1 px-1 text-center text-[11px] leading-tight">
            <LuChartColumn className="size-6 text-[#00ae42]" aria-hidden />
            {t.stats.all}
          </span>
        </button>
      )}
      {plates.map((p) => {
        const names = stats.find((s) => s.plate === p.plate)?.names.join(", ");
        const label = t.plate.replace("{n}", String(p.plate));
        return (
          <button
            key={p.id}
            type="button"
            onClick={() => onSelect(p.id)}
            aria-pressed={selected === p.id}
            aria-label={names ? `${label}: ${names}` : label}
            title={names || label}
            className={tile(selected === p.id)}
          >
            {pictures[p.id] ? (
              // eslint-disable-next-line @next/next/no-img-element -- a data URL
              <img src={pictures[p.id]} alt="" className="size-full object-contain" />
            ) : pictures[p.id] === undefined ? (
              <Spinner size="sm" />
            ) : null}
            <span className="absolute left-1.5 top-0.5 text-xs font-medium">{p.plate}</span>
          </button>
        );
      })}
    </div>
  );
}

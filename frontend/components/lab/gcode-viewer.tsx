"use client";

import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { LuPause, LuPlay } from "react-icons/lu";
import * as THREE from "three";

import { useI18n } from "@/i18n/provider";
import { FEATURES, type Marks, type Toolpath } from "@/lib/gcode";
import { loadPlate } from "@/lib/plate-paths";
import { openStage } from "@/lib/stage";
import { type Beads, beadMaterial, beads, type ColorMode, SPEED_RAMP, toolColor } from "@/lib/toolpath-mesh";

import { duration } from "./plate-stats";

type Extra = "travel" | "retractions" | "toolChanges";
const EXTRAS: { key: Extra; color: string }[] = [
  { key: "travel", color: "#7C9BFF" },
  { key: "retractions", color: "#E23BD0" },
  { key: "toolChanges", color: "#FFD23B" },
];
/** How long the whole print takes to play, in seconds, by speed. */
const PLAY_SECONDS = { 1: 120, 4: 30, 16: 7.5 } as const;
type PlaySpeed = keyof typeof PLAY_SECONDS;

/** The layer segment ``head - 1`` is on: the last one that starts before. */
function layerAt(layerStart: number[], head: number): number {
  let low = 0;
  let high = layerStart.length - 2;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (layerStart[mid] < head) low = mid;
    else high = mid - 1;
  }
  return low;
}

/** How many of the marks come before a segment. */
function before(at: Uint32Array, segment: number): number {
  let low = 0;
  let high = at.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (at[mid] < segment) low = mid + 1;
    else high = mid;
  }
  return low;
}

/**
 * The Lab's preview of a sliced plate (FR-305).
 *
 * Segments sit in file order, so "up to layer n, move k" is a prefix of
 * them, and scrubbing or playing only changes how many are drawn.
 */
export function GcodeViewer({
  plateId,
  slotColors: givenColors,
  bed,
  children,
}: {
  /** The slice file holding the plate's G-code. */
  plateId: string;
  slotColors: (string | null)[];
  bed: [number, number] | null;
  /** Drawn over the top left corner. */
  children?: ReactNode;
}) {
  const { dict } = useI18n();
  const t = dict.lab.viewer;
  const [path, setPath] = useState<Toolpath | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<ColorMode>("filament");
  const [head, setHead] = useState(0); // segments drawn
  const [hidden, setHidden] = useState<ReadonlySet<number>>(new Set());
  const [extras, setExtras] = useState<ReadonlySet<Extra>>(new Set());
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<PlaySpeed>(1);

  // The same colours are the same array, so nothing is recoloured in vain.
  const colorKey = JSON.stringify(givenColors);
  const slotColors = useMemo(() => JSON.parse(colorKey) as (string | null)[], [colorKey]);

  useEffect(() => {
    let cancelled = false;
    setPath(null);
    setError(null);
    setPlaying(false);
    loadPlate(plateId)
      .then((parsed) => {
        if (cancelled) return;
        setPath(parsed);
        setHead(parsed.count);
      })
      .catch(() => !cancelled && setError(t.failed));
    return () => {
      cancelled = true;
    };
  }, [plateId, t.failed]);

  const count = path?.count ?? 0;
  useEffect(() => {
    if (!playing || !count) return;
    let last = performance.now();
    let exact: number | null = null;
    let frame = requestAnimationFrame(function step(now) {
      const passed = Math.min(now - last, 100) / 1000;
      last = now;
      setHead((h) => {
        // Kept apart from the state, which only holds whole segments.
        exact = Math.min((exact ?? h) + (passed / PLAY_SECONDS[speed]) * count, count);
        return Math.max(1, Math.round(exact));
      });
      if (exact !== null && exact >= count) setPlaying(false);
      else frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [playing, speed, count]);

  const layers = path ? path.layerStart.length - 1 : 0;
  const layer = path && layers > 0 ? layerAt(path.layerStart, head) : 0;
  const from = path?.layerStart[layer] ?? 0;
  const to = path?.layerStart[layer + 1] ?? 0;
  const scrub = (next: number) => {
    setPlaying(false);
    setHead(next);
  };
  const toggle = <T,>(set: ReadonlySet<T>, item: T): ReadonlySet<T> => {
    const next = new Set(set);
    if (!next.delete(item)) next.add(item);
    return next;
  };

  return (
    <div className="flex flex-col gap-2">
      <div className="relative h-[560px] overflow-hidden rounded-xl border border-separator bg-[#2b2d31]">
        {path ? (
          <Scene
            path={path}
            head={head}
            layer={layer}
            mode={mode}
            hidden={hidden}
            extras={extras}
            slotColors={slotColors}
            bed={bed}
          />
        ) : (
          <p className="absolute inset-0 grid place-items-center text-sm text-white/70">{error ?? t.loading}</p>
        )}
        {children && <div className="absolute left-3 top-3 max-h-[calc(100%-4rem)] overflow-y-auto">{children}</div>}
        {path && layers > 0 && (
          <div className="absolute inset-y-4 right-3 flex flex-col items-center gap-2 text-xs text-white">
            <span className="rounded bg-black/50 px-1.5 py-0.5 tabular-nums">
              {layer + 1} · {path.layerZ[layer]?.toFixed(2)} mm
            </span>
            <input
              type="range"
              min={0}
              max={layers - 1}
              value={layer}
              onChange={(e) => scrub(path.layerStart[Number(e.target.value) + 1])}
              aria-label={t.layer}
              className="flex-1 accent-[#00ae42] [direction:rtl] [writing-mode:vertical-lr]"
            />
            <span className="rounded bg-black/50 px-1.5 py-0.5">1</span>
          </div>
        )}
        {path && count > 0 && (
          <div className="absolute bottom-3 left-3 right-16 flex items-center gap-2 text-white">
            <button
              type="button"
              aria-label={playing ? t.pause : t.play}
              title={playing ? t.pause : t.play}
              onClick={() => {
                if (!playing && head >= count) setHead(1); // from the start again
                setPlaying(!playing);
              }}
              className="grid size-8 shrink-0 place-items-center rounded-full bg-black/60 hover:bg-black/80"
            >
              {playing ? <LuPause className="size-4" aria-hidden /> : <LuPlay className="size-4" aria-hidden />}
            </button>
            <button
              type="button"
              aria-label={t.playSpeed}
              title={t.playSpeed}
              onClick={() => setSpeed(speed === 1 ? 4 : speed === 4 ? 16 : 1)}
              className="w-9 shrink-0 rounded-full bg-black/60 py-1 text-xs tabular-nums hover:bg-black/80"
            >
              {speed}×
            </button>
            <input
              type="range"
              min={from + 1}
              max={Math.max(to, from + 1)}
              value={Math.min(Math.max(head, from + 1), to)}
              onChange={(e) => scrub(Number(e.target.value))}
              aria-label={t.moves}
              className="min-w-0 flex-1 accent-[#00ae42]"
            />
          </div>
        )}
      </div>
      {path && (
        <div className="flex flex-col gap-2 text-xs">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <div className="flex overflow-hidden rounded-lg border border-separator">
              {(["filament", "feature", "speed"] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  aria-pressed={mode === m}
                  onClick={() => setMode(m)}
                  className={`px-2.5 py-1 ${mode === m ? "bg-accent text-accent-foreground" : "hover:bg-default"}`}
                >
                  {t.modes[m]}
                </button>
              ))}
            </div>
            {EXTRAS.map(({ key, color }) => (
              <button
                key={key}
                type="button"
                aria-pressed={extras.has(key)}
                disabled={path[key].at.length === 0}
                onClick={() => setExtras(toggle(extras, key))}
                className={`flex items-center gap-1.5 disabled:opacity-30 ${extras.has(key) ? "" : "opacity-50"}`}
              >
                <span className="size-3 rounded-sm border border-separator" style={{ background: color }} />
                {t.extras[key]}
              </button>
            ))}
          </div>
          {mode === "filament" && (
            <ul className="flex flex-wrap gap-x-3 gap-y-1">
              {path.tools.map((tool) => (
                <li key={tool} className="flex items-center gap-1.5">
                  <span
                    className="size-3 rounded-full border border-separator"
                    style={{ background: slotColors[tool] ?? toolColor(tool) }}
                  />
                  {t.slot.replace("{n}", String(tool + 1))}
                </li>
              ))}
            </ul>
          )}
          {mode === "speed" && (
            <div className="flex items-center gap-2 tabular-nums">
              {Math.round(path.speeds.min)}
              <span
                className="h-3 w-56 rounded-sm"
                style={{ background: `linear-gradient(to right, ${SPEED_RAMP.join(", ")})` }}
              />
              {Math.round(path.speeds.max)} mm/s
            </div>
          )}
          {mode === "feature" && (
            <div className="flex flex-col gap-1">
              <ul className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
                {path.usage.map(({ feature, seconds, grams }) => (
                  <li key={feature}>
                    <button
                      type="button"
                      aria-pressed={!hidden.has(feature)}
                      className={`flex w-full items-center gap-1.5 tabular-nums ${hidden.has(feature) ? "opacity-40 line-through" : ""}`}
                      onClick={() => setHidden(toggle(hidden, feature))}
                    >
                      <span
                        className="size-3 shrink-0 rounded-sm border border-separator"
                        style={{ background: FEATURES[feature].color }}
                      />
                      <span className="flex-1 truncate text-left">
                        {t.features[FEATURES[feature].name] ?? FEATURES[feature].name}
                      </span>
                      {seconds !== null && <span className="text-muted">≈ {duration(seconds)}</span>}
                      {grams !== null && <span className="w-14 text-right">{grams.toFixed(2)} g</span>}
                    </button>
                  </li>
                ))}
                {path.travelSeconds !== null && (
                  <li className="flex items-center gap-1.5 text-muted tabular-nums">
                    <span className="size-3 shrink-0" />
                    <span className="flex-1">{t.extras.travel}</span>
                    <span>≈ {duration(path.travelSeconds)}</span>
                    <span className="w-14" />
                  </li>
                )}
              </ul>
              <p className="text-muted">{t.approximate}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** Lines or dots for what happens between segments, one layer at a time. */
function markObject(marks: Marks, key: Extra, color: string) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(marks.points, 3));
  const lines = key === "travel";
  const material = lines
    ? new THREE.LineBasicMaterial({ color })
    : new THREE.PointsMaterial({ color, size: key === "toolChanges" ? 9 : 5, sizeAttenuation: false });
  const object = lines ? new THREE.LineSegments(geometry, material) : new THREE.Points(geometry, material);
  object.frustumCulled = false;
  object.renderOrder = 1;
  const each = lines ? 2 : 1;
  return {
    object,
    show(from: number, to: number) {
      const first = before(marks.at, from);
      geometry.setDrawRange(first * each, (before(marks.at, to) - first) * each);
    },
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}

type Drawing = {
  scene: THREE.Scene;
  render: () => void;
  paint: ReturnType<typeof beadMaterial>["paint"];
  material: THREE.ShaderMaterial;
  /** Everything; for a large print, only made when something is hidden. */
  whole: Beads | null;
  shell: Beads | null;
  /** The layers being looked into, of a large print. */
  detail: { beads: Beads; layer: number } | null;
  marks: Record<Extra, ReturnType<typeof markObject>>;
  nozzle: THREE.Mesh;
};

/** Layers drawn in full under the current one: infill is seen through. */
const DEEP = 3;

function Scene({
  path,
  head,
  layer,
  mode,
  hidden,
  extras,
  slotColors,
  bed,
}: {
  path: Toolpath;
  head: number;
  layer: number;
  mode: ColorMode;
  hidden: ReadonlySet<number>;
  extras: ReadonlySet<Extra>;
  slotColors: (string | null)[];
  bed: [number, number] | null;
}) {
  const mountRef = useRef<HTMLDivElement>(null);
  const ref = useRef<Drawing | null>(null);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;
    const stage = openStage(mount, bed, path.bounds);
    const { material, paint } = beadMaterial(path.speeds);
    const nozzle = new THREE.Mesh(
      new THREE.ConeGeometry(1.6, 5, 16).rotateX(-Math.PI / 2).translate(0, 0, 2.5),
      new THREE.MeshLambertMaterial({ color: "#e8e8e8" }),
    );
    stage.scene.add(nozzle);
    const marks = Object.fromEntries(
      EXTRAS.map(({ key, color }) => [key, markObject(path[key], key, color)]),
    ) as Drawing["marks"];
    for (const m of Object.values(marks)) stage.scene.add(m.object);
    const drawing: Drawing = {
      scene: stage.scene,
      render: stage.render,
      paint,
      material,
      whole: null,
      shell: path.shell && beads(path.shell, material),
      detail: null,
      marks,
      nozzle,
    };
    if (drawing.shell) stage.scene.add(drawing.shell.mesh);
    ref.current = drawing;
    return () => {
      ref.current = null;
      for (const b of [drawing.whole, drawing.shell, drawing.detail?.beads]) b?.dispose();
      for (const m of Object.values(marks)) m.dispose();
      nozzle.geometry.dispose();
      (nozzle.material as THREE.Material).dispose();
      material.dispose();
      stage.close();
    };
  }, [path, bed]);

  // Runs after the scene is made anew, so `bed` is among its reasons too.
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    d.paint(mode, slotColors, hidden);

    // Hiding what covers the inside means drawing the inside.
    const inFull = !path.shell || hidden.size > 0;
    if (inFull && !d.whole) {
      d.whole = beads(path, d.material);
      d.scene.add(d.whole.mesh);
    }
    if (d.whole) {
      d.whole.show(head);
      d.whole.mesh.visible = inFull && head > 0;
    }
    if (path.shell && d.shell) {
      const first = Math.max(layer - DEEP + 1, 0);
      if (d.detail?.layer !== layer) {
        if (d.detail) {
          d.scene.remove(d.detail.beads.mesh);
          d.detail.beads.dispose();
        }
        d.detail = { layer, beads: beads(path, d.material, path.layerStart[first], path.layerStart[layer + 1]) };
        d.scene.add(d.detail.beads.mesh);
      }
      d.detail.beads.show(head);
      d.shell.show(path.shell.layerStart[first]);
      if (inFull) d.detail.beads.mesh.visible = d.shell.mesh.visible = false;
    }

    for (const { key } of EXTRAS) {
      d.marks[key].object.visible = extras.has(key);
      d.marks[key].show(path.layerStart[layer], head < path.layerStart[layer + 1] ? head : head + 1);
    }
    // The nozzle, while the print is not whole.
    d.nozzle.visible = head > 0 && head < path.count;
    if (d.nozzle.visible) d.nozzle.position.fromArray(path.ends, (head - 1) * 6 + 3);
    d.render();
  }, [path, bed, head, layer, mode, hidden, extras, slotColors]);

  return <div ref={mountRef} className="absolute inset-0" />;
}

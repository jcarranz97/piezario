"use client";

import { type ReactNode, useEffect, useMemo, useRef } from "react";

import type { ModelPlate } from "@/lib/model-file";
import { modelGroup } from "@/lib/model-mesh";
import { openStage } from "@/lib/stage";

/** The part before it is sliced, on the bed, in its filaments' colours. */
export function ModelViewer({
  plate,
  slotColors: givenColors,
  bed,
  message,
  children,
}: {
  /** Null while it loads, or when it cannot be shown. */
  plate: ModelPlate | null;
  slotColors: (string | null)[];
  bed: [number, number] | null;
  message: string;
  /** Drawn over the bottom left corner. */
  children?: ReactNode;
}) {
  const mountRef = useRef<HTMLDivElement>(null);
  const modelRef = useRef<{ recolor: (c: (string | null)[]) => void; render: () => void } | null>(null);
  const colorKey = JSON.stringify(givenColors);
  const slotColors = useMemo(() => JSON.parse(colorKey) as (string | null)[], [colorKey]);
  const [bedX, bedY] = bed ?? [null, null];

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount || !plate) return;
    // In the middle of this printer's bed, whichever one it was saved for.
    const { min, max } = plate;
    const size = [max[0] - min[0], max[1] - min[1], max[2] - min[2]];
    const [w, h] = bedX && bedY ? [bedX, bedY] : [Math.max(size[0], 220), Math.max(size[1], 220)];
    const at: [number, number, number] = [(w - size[0]) / 2, (h - size[1]) / 2, 0];
    const stage = openStage(mount, [w, h], { min: at, max: [at[0] + size[0], at[1] + size[1], size[2]] });
    const model = modelGroup(plate, []);
    model.group.position.set(at[0] - min[0], at[1] - min[1], -min[2]);
    stage.scene.add(model.group);
    modelRef.current = { recolor: model.recolor, render: stage.render };
    return () => {
      modelRef.current = null;
      model.dispose();
      stage.close();
    };
  }, [plate, bedX, bedY]);

  useEffect(() => {
    modelRef.current?.recolor(slotColors);
    modelRef.current?.render();
  }, [slotColors, plate, bedX, bedY]);

  return (
    <div className="relative h-[560px] overflow-hidden rounded-xl border border-separator bg-[#2b2d31]">
      <div ref={mountRef} className="absolute inset-0" />
      {!plate && <p className="absolute inset-0 grid place-items-center px-6 text-center text-sm text-white/70">{message}</p>}
      {children && <div className="absolute bottom-3 left-3">{children}</div>}
    </div>
  );
}

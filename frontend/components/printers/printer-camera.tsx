"use client";

import { Button, Spinner } from "@heroui/react";
import { useEffect, useState } from "react";
import { LuVideo, LuVideoOff } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";

const EVERY_MS = 1000;

/** What a printer's camera sees, a picture a second, once asked for. */
export function PrinterCamera({ printerId, name }: { printerId: string; name: string }) {
  const { dict } = useI18n();
  const t = dict.printing;
  const [on, setOn] = useState(false);
  return (
    <div className="flex flex-col gap-2">
      {on && <View printerId={printerId} name={name} />}
      <Button size="sm" variant="secondary" className="self-start" onPress={() => setOn(!on)}>
        {on ? <LuVideoOff className="size-3.5" aria-hidden /> : <LuVideo className="size-3.5" aria-hidden />}
        {on ? t.unwatch : t.watch}
      </Button>
    </div>
  );
}

function View({ printerId, name }: { printerId: string; name: string }) {
  const { dict } = useI18n();
  const t = dict.printing;
  const [image, setImage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    let shown: string | null = null;
    function show(next: string | null) {
      if (shown) URL.revokeObjectURL(shown);
      shown = next;
      setImage(next);
    }
    async function look() {
      try {
        // Hidden, it stops asking, and the printer is left alone.
        if (document.visibilityState === "visible") {
          const r = await fetch(`/api/printers/printers/${printerId}/camera`, { cache: "no-store" });
          const blob = r.status === 200 ? await r.blob() : null;
          const said = r.ok ? null : ((await r.json().catch(() => null))?.error?.message ?? `HTTP ${r.status}`);
          if (!live) return;
          // No picture of now is better than an old one passing for it.
          show(blob && URL.createObjectURL(blob));
          setError(said);
        }
      } catch (e) {
        if (!live) return;
        show(null);
        setError((e as Error).message);
      }
      if (live) timer = setTimeout(look, EVERY_MS);
    }
    look();
    return () => {
      live = false;
      clearTimeout(timer);
      if (shown) URL.revokeObjectURL(shown);
    };
  }, [printerId]);

  return (
    <div className="flex aspect-video items-center justify-center overflow-hidden rounded-lg bg-black text-sm text-white">
      {image ? (
        // eslint-disable-next-line @next/next/no-img-element -- a blob, new every second
        <img src={image} alt={t.view.replace("{name}", name)} className="size-full object-contain" />
      ) : error ? (
        <p className="p-4 text-center">{error}</p>
      ) : (
        <span className="flex items-center gap-2">
          <Spinner size="sm" /> {t.waking}
        </span>
      )}
    </div>
  );
}

"use client";

import { Button, Card, Chip } from "@heroui/react";
import { useState } from "react";
import { LuPencil, LuPlus } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import type { CostSettings, Filament } from "@/lib/types";

import { FilamentDialog } from "./filament-dialog";
import { money } from "./format";

/** The Filaments tab: one card per product, its colors as swatches. */
export function FilamentsBrowser({
  catalogId,
  slug,
  filaments,
  rates,
}: {
  catalogId: string;
  slug: string;
  filaments: Filament[];
  rates: CostSettings;
}) {
  const { dict } = useI18n();
  const t = dict.inventory.filaments;
  const [editing, setEditing] = useState<Filament | "new" | null>(null);
  const materials = [
    ...new Set([
      ...filaments.map((f) => f.material).filter((m): m is string => Boolean(m)),
      ...Object.keys(rates.filament_per_kg_by_type),
      "PLA",
      "PETG",
      "TPU",
      "ABS",
    ]),
  ].sort();

  /** Where the price comes from when the product has none (FR-115). */
  const rateFor = (f: Filament): { value: string | null; source: string } => {
    if (f.price_per_kg) return { value: f.price_per_kg, source: t.ownPrice };
    const byType = f.material ? rates.filament_per_kg_by_type[f.material.toUpperCase()] : undefined;
    if (byType)
      return {
        value: byType,
        source: t.materialRate.replace("{material}", f.material ?? ""),
      };
    return { value: rates.filament_per_kg, source: t.defaultRate };
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted">{t.intro}</p>
        <Button onPress={() => setEditing("new")}>
          <LuPlus className="size-4" aria-hidden />
          {t.add}
        </Button>
      </div>
      {filaments.length === 0 ? (
        <Card>
          <Card.Content className="py-10 text-center text-sm text-muted">{t.empty}</Card.Content>
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {filaments.map((f) => {
            const rate = rateFor(f);
            return (
              <Card key={f.id}>
                <Card.Header className="flex flex-row items-start justify-between gap-2">
                  <div className="min-w-0">
                    <Card.Title className="truncate">{f.name}</Card.Title>
                    <Card.Description>{[f.brand, f.key].filter(Boolean).join(" · ")}</Card.Description>
                  </div>
                  <div className="flex items-center gap-1">
                    {f.material && (
                      <Chip size="sm" variant="soft">
                        {f.material}
                      </Chip>
                    )}
                    <Button
                      isIconOnly
                      size="sm"
                      variant="ghost"
                      aria-label={`${t.edit} ${f.name}`}
                      onPress={() => setEditing(f)}
                    >
                      <LuPencil className="size-4" aria-hidden />
                    </Button>
                  </div>
                </Card.Header>
                <Card.Content className="flex flex-col gap-3 text-sm">
                  <p>
                    <span className="font-semibold">
                      {money(rates.currency, rate.value)}
                      {rate.value && <span className="font-normal text-muted"> / kg</span>}
                    </span>{" "}
                    <span className="text-xs text-muted">· {rate.source}</span>
                  </p>
                  {f.colors.length > 0 && (
                    <ul className="flex flex-wrap gap-1.5" aria-label={t.colors}>
                      {f.colors.map((c, i) => (
                        <li
                          key={i}
                          title={[c.name, c.hex].filter(Boolean).join(" · ")}
                          className="size-6 rounded-full border border-separator"
                          style={{ background: c.hex ?? "transparent" }}
                        >
                          <span className="sr-only">{c.name || c.hex}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {f.notes && <p className="text-xs text-muted">{f.notes}</p>}
                </Card.Content>
              </Card>
            );
          })}
        </div>
      )}
      {editing && (
        <FilamentDialog
          key={editing === "new" ? "new" : editing.id}
          catalogId={catalogId}
          slug={slug}
          filament={editing === "new" ? null : editing}
          materials={materials}
          isOpen
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}

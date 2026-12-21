"use client";

import { Button, Card, Input } from "@heroui/react";
import { useState } from "react";
import { LuPlus, LuTrash2 } from "react-icons/lu";

import { saveCostSettingsAction } from "@/actions/inventory.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { CostSettings } from "@/lib/types";

import { Field, amount, useSave } from "./fields";
import { money } from "./format";

type Key = Exclude<keyof CostSettings, "seeded" | "filament_per_kg_by_type">;

function plain(value: string | null): string {
  return value === null ? "" : String(Number(value));
}

/** The catalog's rates (FR-129 to FR-131), as the desktop's Others tab. */
export function RatesForm({ catalogId, slug, rates }: { catalogId: string; slug: string; rates: CostSettings }) {
  const { dict } = useI18n();
  const t = dict.inventory.rates;
  const { pending, error, run } = useSave();
  const [saved, setSaved] = useState(false);
  const [values, setValues] = useState<Record<Key, string>>(() => {
    const out = {} as Record<Key, string>;
    for (const [k, v] of Object.entries(rates)) {
      if (k === "seeded" || k === "filament_per_kg_by_type") continue;
      out[k as Key] = k === "currency" ? String(v) : plain(v as string | null);
    }
    return out;
  });
  const [byType, setByType] = useState(
    Object.entries(rates.filament_per_kg_by_type).map(([material, rate]) => ({
      material,
      rate: plain(rate),
    })),
  );

  const set = (key: Key) => (value: string) => {
    setSaved(false);
    setValues((all) => ({ ...all, [key]: value }));
  };
  const field = (key: Key, opts: { help?: string; optional?: boolean } = {}) => (
    <Field
      label={t.fields[key]}
      value={values[key]}
      onChange={set(key)}
      numeric={key !== "currency"}
      optional={opts.optional ?? true}
      help={opts.help ?? t.help[key]}
    />
  );

  // The machine rate the cost card will use (FR-133), shown as it is typed.
  const n = (key: Key) => (values[key].trim() === "" ? null : Number(values[key]));
  const depreciation =
    n("lifespan_hours") && (n("printer_price") !== null || n("maintenance_cost") !== null)
      ? ((n("printer_price") ?? 0) + (n("maintenance_cost") ?? 0)) / (n("lifespan_hours") as number)
      : null;
  const power =
    n("power_watts") !== null && n("electricity_per_kwh") !== null
      ? ((n("power_watts") as number) / 1000) * (n("electricity_per_kwh") as number)
      : null;
  const machine = depreciation === null && power === null ? null : (depreciation ?? 0) + (power ?? 0);

  const save = () => {
    const body: Record<string, unknown> = { filament_per_kg_by_type: {} };
    for (const [k, v] of Object.entries(values)) body[k] = k === "currency" ? v.trim() || "$" : amount(v);
    for (const level of ["low", "medium", "high"] as const) {
      const key = `failure_risk_${level}` as Key;
      body[key] = amount(values[key]) ?? { low: "1.1", medium: "1.3", high: "1.7" }[level];
    }
    const types: Record<string, string> = {};
    for (const row of byType) {
      const rate = amount(row.rate);
      if (row.material.trim() && rate !== null) types[row.material.trim().toUpperCase()] = rate;
    }
    body.filament_per_kg_by_type = types;
    run(
      () => saveCostSettingsAction(catalogId, slug, body),
      () => setSaved(true),
    );
  };

  const section = (title: string, intro: string, children: React.ReactNode) => (
    <Card>
      <Card.Header>
        <Card.Title>{title}</Card.Title>
        <Card.Description>{intro}</Card.Description>
      </Card.Header>
      <Card.Content className="grid gap-4 sm:grid-cols-2">{children}</Card.Content>
    </Card>
  );

  return (
    <div className="flex flex-col gap-6">
      {!rates.seeded && <p className="text-sm text-muted">{t.unseeded}</p>}
      {section(
        t.materials,
        t.materialsIntro,
        <>
          {field("currency", { optional: false })}
          {field("filament_per_kg")}
          <div className="flex flex-col gap-2 sm:col-span-2">
            <span className="text-sm font-medium">{t.byType}</span>
            <span className="text-xs text-muted">{t.byTypeHelp}</span>
            {byType.map((row, index) => (
              <div key={index} className="flex items-center gap-2">
                <Input
                  aria-label={t.material}
                  placeholder="PETG"
                  value={row.material}
                  onChange={(e) =>
                    setByType((all) => all.map((r, i) => (i === index ? { ...r, material: e.target.value } : r)))
                  }
                  className="w-32 uppercase"
                />
                <Input
                  aria-label={t.ratePerKg}
                  placeholder="27.99"
                  inputMode="decimal"
                  value={row.rate}
                  onChange={(e) =>
                    setByType((all) => all.map((r, i) => (i === index ? { ...r, rate: e.target.value } : r)))
                  }
                  className="w-32"
                />
                <span className="text-sm text-muted">/ kg</span>
                <Button
                  isIconOnly
                  size="sm"
                  variant="ghost"
                  aria-label={dict.common.remove}
                  onPress={() => setByType((all) => all.filter((_, i) => i !== index))}
                >
                  <LuTrash2 className="size-4" aria-hidden />
                </Button>
              </div>
            ))}
            <Button
              size="sm"
              variant="tertiary"
              className="self-start"
              onPress={() => setByType((all) => [...all, { material: "", rate: "" }])}
            >
              <LuPlus className="size-4" aria-hidden />
              {t.addMaterial}
            </Button>
          </div>
          <div className="grid gap-4 sm:col-span-2 sm:grid-cols-3">
            {field("failure_risk_low", { optional: false })}
            {field("failure_risk_medium", { optional: false })}
            {field("failure_risk_high", { optional: false })}
          </div>
        </>,
      )}
      {section(
        t.machine,
        t.machineIntro,
        <>
          {field("printer_price")}
          {field("maintenance_cost")}
          {field("lifespan_hours")}
          {field("power_watts")}
          {field("electricity_per_kwh")}
          <div className="flex flex-col justify-end rounded-lg bg-default p-3 text-sm">
            <span className="text-muted">{t.machineRate}</span>
            <span className="text-lg font-semibold">
              {machine === null ? t.machineRateNone : `${money(values.currency || "$", machine)} / h`}
            </span>
          </div>
        </>,
      )}
      {section(
        t.laborShipping,
        t.laborShippingIntro,
        <>
          {field("labor_per_hour")}
          {field("shipping_cost")}
        </>,
      )}
      {section(
        t.pricing,
        t.pricingIntro,
        <>
          {field("markup_percent")}
          {field("tax_percent")}
        </>,
      )}
      <FormAlert error={error} success={saved ? dict.common.saved : null} />
      <div className="flex justify-end">
        <Button isDisabled={pending} onPress={save}>
          {dict.common.save}
        </Button>
      </div>
    </div>
  );
}

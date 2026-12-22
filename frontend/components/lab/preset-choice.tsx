"use client";

import { Alert, Button, Card, Checkbox, Label, SearchField, Spinner } from "@heroui/react";
import { useEffect, useMemo, useState } from "react";

import { useI18n } from "@/i18n/provider";
import type { PresetChoice, SlicerFamily } from "@/lib/types";

const API = "/api/slicing";
/** Rows drawn at once; a search narrows the rest. */
const SHOWN = 150;

type Field = "machines" | "processes" | "filaments";
const ALL: Record<Field, keyof PresetChoice> = {
  machines: "all_machines",
  processes: "all_processes",
  filaments: "all_filaments",
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${API}/${path}`, { cache: "no-store", ...init });
  const body = await r.json().catch(() => null);
  if (!r.ok) throw new Error(body?.error?.message ?? `HTTP ${r.status}`);
  return body as T;
}

function Column({
  title,
  options,
  selected,
  onToggle,
  empty,
  disabled,
}: {
  title: string;
  options: string[];
  selected: string[];
  onToggle: (name: string, on: boolean) => void;
  empty?: string;
  disabled: boolean;
}) {
  const { dict } = useI18n();
  const t = dict.presetChoice;
  const [query, setQuery] = useState("");
  const [onlySelected, setOnlySelected] = useState(false);
  const chosen = useMemo(() => new Set(selected), [selected]);
  const shown = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    // Chosen first, so they are never lost below the cut.
    return [...options]
      .filter((o) => !onlySelected || chosen.has(o))
      .filter((o) => words.every((w) => o.toLowerCase().includes(w)))
      .sort((a, b) => Number(chosen.has(b)) - Number(chosen.has(a)));
  }, [options, query, onlySelected, chosen]);

  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="font-medium">{title}</h3>
        <span className="text-xs text-muted">{t.selected.replace("{n}", String(selected.length))}</span>
      </div>
      <SearchField aria-label={t.search} value={query} onChange={setQuery}>
        <SearchField.Group>
          <SearchField.SearchIcon />
          <SearchField.Input placeholder={t.search} />
          <SearchField.ClearButton />
        </SearchField.Group>
      </SearchField>
      <Checkbox isSelected={onlySelected} onChange={setOnlySelected}>
        <Checkbox.Content>
          <Checkbox.Control>
            <Checkbox.Indicator />
          </Checkbox.Control>
          <Label className="text-xs">{t.onlySelected}</Label>
        </Checkbox.Content>
      </Checkbox>
      <div className="flex h-80 flex-col gap-1 overflow-y-auto rounded-lg border border-default p-2">
        {options.length === 0 && empty ? <p className="text-sm text-muted">{empty}</p> : null}
        {shown.slice(0, SHOWN).map((name) => (
          <Checkbox
            key={name}
            isSelected={chosen.has(name)}
            isDisabled={disabled}
            onChange={(on) => onToggle(name, on)}
          >
            <Checkbox.Content>
              <Checkbox.Control>
                <Checkbox.Indicator />
              </Checkbox.Control>
              <Label className="text-sm">{name}</Label>
            </Checkbox.Content>
          </Checkbox>
        ))}
        {shown.length > SHOWN ? <p className="text-xs text-muted">+{shown.length - SHOWN}…</p> : null}
      </div>
    </div>
  );
}

/** Which of the slicers' own presets a catalog's Lab offers. */
export function PresetChoiceSettings({ catalogId }: { catalogId: string }) {
  const { dict } = useI18n();
  const t = dict.presetChoice;
  const [families, setFamilies] = useState<SlicerFamily[] | null>(null);
  const [family, setFamily] = useState<string | null>(null);
  const [choice, setChoice] = useState<PresetChoice | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    call<SlicerFamily[]>("slicers")
      .then((all) => {
        const active = all.filter((f) => f.active);
        setFamilies(active);
        setFamily(active[0]?.key ?? null);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    if (!family) return;
    setChoice(null);
    call<PresetChoice>(`catalogs/${catalogId}/slicing/choice?family=${family}`)
      .then(setChoice)
      .catch((e: Error) => setError(e.message));
  }, [catalogId, family]);

  async function toggle(field: Field, name: string, on: boolean) {
    if (!choice || !family) return;
    const next = on ? [...choice[field], name] : choice[field].filter((n) => n !== name);
    const body = {
      machines: choice.machines,
      processes: choice.processes,
      filaments: choice.filaments,
      [field]: next,
    };
    setChoice({ ...choice, [field]: next });
    setSaving(true);
    setError(null);
    try {
      setChoice(
        await call<PresetChoice>(`catalogs/${catalogId}/slicing/choice?family=${family}`, {
          method: "PUT",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(body),
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <Card.Header>
        <Card.Title className="flex items-center gap-2">
          {t.heading}
          {saving ? <Spinner size="sm" /> : null}
        </Card.Title>
        <Card.Description>{t.help}</Card.Description>
      </Card.Header>
      <Card.Content className="flex flex-col gap-4">
        {error ? (
          <Alert status="danger">
            <Alert.Content>
              <Alert.Description>{error}</Alert.Description>
            </Alert.Content>
          </Alert>
        ) : null}
        {families === null ? <Spinner /> : null}
        {families?.length === 0 ? <p className="text-sm text-muted">{t.noSlicer}</p> : null}
        {families && families.length > 1 ? (
          <div className="flex flex-wrap gap-1">
            {families.map((f) => (
              <Button
                key={f.key}
                size="sm"
                variant={family === f.key ? "primary" : "ghost"}
                onPress={() => setFamily(f.key)}
              >
                {f.label}
              </Button>
            ))}
          </div>
        ) : null}
        {choice ? (
          <>
            <p className="text-xs text-muted">
              {families?.find((f) => f.key === family)?.label} · {t.version.replace("{v}", choice.version)}
            </p>
            <div className="grid gap-4 lg:grid-cols-3">
              {(["machines", "processes", "filaments"] as const).map((field) => (
                <Column
                  key={field}
                  title={t[field]}
                  options={[...new Set([...(choice[ALL[field]] as string[]), ...choice[field]])].sort()}
                  selected={choice[field]}
                  onToggle={(name, on) => toggle(field, name, on)}
                  empty={field === "machines" ? undefined : t.pickMachine}
                  disabled={saving}
                />
              ))}
            </div>
          </>
        ) : family ? (
          <Spinner />
        ) : null}
      </Card.Content>
    </Card>
  );
}

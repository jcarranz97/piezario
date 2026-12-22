"use client";

import { Button, Modal, SearchField, Spinner } from "@heroui/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { LuSlidersHorizontal, LuUndo2 } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import type { ProcessSetting, ProcessSettings } from "@/lib/types";

/** Where a setting's value comes from, when it is not the preset's. */
type Origin = "here" | "file" | "project" | "slice" | "part";
type Values = Record<string, string>;

export type Modified = { setting: ProcessSetting; value: string; origin: Origin };

/** The settings that send the supports to a filament by its number. */
const SUPPORT_SLOTS = ["support_filament", "support_interface_filament"];

/**
 * Where the supports go when the preset's filament is one of the part's.
 *
 * A preset that prints the interface in another material says "filament 2",
 * thinking of a part in one colour. In a part with two, that is its second
 * colour, and the other material comes after: the first number left free.
 */
function freeSlot(wanted: number, taken: number[]): number {
  let slot = wanted;
  while (taken.includes(slot)) slot += 1;
  return slot;
}

/** Whether two values are one, however they are written. */
function same(a: string, b: string): boolean {
  if (a === b) return true;
  const number = /^-?\d+(\.\d+)?%?$/;
  return number.test(a) && number.test(b) && a.endsWith("%") === b.endsWith("%") && parseFloat(a) === parseFloat(b);
}

const ON = (v: string | undefined) => v !== undefined && parseFloat(v) > 0;

/** A value as it is read. The names are the slicers' own, in English. */
function shown(s: ProcessSetting, value: string): string {
  if (s.kind === "bool") return value === "1" ? "On" : "Off";
  if (s.kind === "choice") return s.choices.find(([c]) => c === value)?.[1] ?? value;
  const unit = s.unit?.replace(/ or %$/, "") ?? "";
  return !unit || value.endsWith("%") ? value : `${value} ${unit}`;
}

/** What was typed, as the server takes it; null when it would not. */
function typed(s: ProcessSetting, text: string): string | null {
  const m = /^(-?\d{1,7}(?:\.\d{1,6})?)\s*(%?)$/.exec(text.trim().replace(",", "."));
  if (!m) return null;
  const n = parseFloat(m[1]);
  const percent = m[2] === "%";
  if (percent && s.kind !== "percent" && s.kind !== "float_or_percent") return null;
  if (s.kind === "int" && !Number.isInteger(n)) return null;
  const [low, high] = percent && s.kind === "float_or_percent" ? [0, 1000] : [s.low, s.high];
  if (n < low || n > high) return null;
  return `${n}${percent || s.kind === "percent" ? "%" : ""}`;
}

/**
 * A process's settings and what is changed in them.
 *
 * A setting is what was changed here; else what the file says, else what
 * the project keeps, else the preset's, with the supports' filament moved
 * off the part's own colours (``taken``). A slice opened from its link is
 * taken as it was made, whatever the file and the project say now.
 */
export function useProcessSettings(
  preset: { catalogId: string; family: string | null; machine: string | null; process: string | null },
  file: { kind: string; id: string },
  reopened: { family: string; changes: Values } | null,
  taken: number[],
) {
  const { catalogId, family, machine, process } = preset;
  const path =
    family && machine && process
      ? `catalogs/${catalogId}/slicing/process-settings?${new URLSearchParams({ family, machine, process, kind: file.kind, file_id: file.id })}`
      : null;
  const [loaded, setLoaded] = useState<{ path: string; data: ProcessSettings } | null>(null);
  const [failed, setFailed] = useState<{ path: string; message: string } | null>(null);
  // Null is the preset's value, asked for over the file's.
  const [edits, setEdits] = useState<Record<string, string | null>>({});

  useEffect(() => {
    if (!path) return;
    let live = true;
    (async () => {
      const r = await fetch(`/api/slicing/${path}`, { cache: "no-store" });
      const body = await r.json().catch(() => null);
      if (!r.ok) throw new Error(body?.error?.message ?? `HTTP ${r.status}`);
      if (live) setLoaded({ path, data: body as ProcessSettings });
    })().catch((e: Error) => live && setFailed({ path, message: e.message }));
    return () => {
      live = false;
    };
  }, [path]);

  const data = loaded?.data ?? null;
  const past = reopened && reopened.family === family ? reopened.changes : null;
  const { values, modified } = useMemo(() => {
    const values: Values = {};
    const modified: Modified[] = [];
    const untouched: ProcessSetting[] = [];
    for (const s of data?.settings ?? []) {
      const layers: [Origin, string | null | undefined][] = [
        ["here", edits[s.key]],
        ...(past
          ? ([["slice", past[s.key]]] as [Origin, string | undefined][])
          : ([
              ["file", data?.own[s.key]],
              ["project", data?.project[s.key]],
            ] as [Origin, string | undefined][])),
      ];
      const [origin, value] = layers.find(
        // Another slicer may not have the choice.
        ([, v]) => v !== undefined && (v === null || s.kind !== "choice" || s.choices.some(([c]) => c === v)),
      ) ?? ["here", null];
      if (SUPPORT_SLOTS.includes(s.key) && layers.every(([, v]) => v === undefined)) untouched.push(s);
      values[s.key] = value ?? s.value;
      if (value != null && !same(value, s.value)) modified.push({ setting: s, value, origin });
    }
    if (values.enable_support === "1" || ON(values.raft_layers)) {
      for (const s of untouched) {
        const wanted = parseInt(s.value, 10);
        // 0 is whatever the part prints with, and 1 its main filament.
        const slot = wanted > 1 ? freeSlot(wanted, taken) : wanted;
        if (slot === wanted) continue;
        values[s.key] = String(slot);
        modified.push({ setting: s, value: String(slot), origin: "part" });
      }
    }
    return { values, modified };
  }, [data, edits, past, taken]);

  const set = useCallback((key: string, value: string | null) => setEdits((all) => ({ ...all, [key]: value })), []);
  const revertAll = useCallback(
    () => setEdits((all) => ({ ...all, ...Object.fromEntries(modified.map((m) => [m.setting.key, null])) })),
    [modified],
  );
  const projectKept = useCallback(
    (changes: Values) => setLoaded((l) => l && { ...l, data: { ...l.data, project: changes } }),
    [],
  );

  return {
    data,
    values,
    modified,
    changes: useMemo(() => Object.fromEntries(modified.map((m) => [m.setting.key, m.value])), [modified]),
    /** They are those of the preset chosen, not of the one before. */
    ready: loaded !== null && loaded.path === path,
    error: failed && failed.path === path ? failed.message : null,
    set,
    revertAll,
    projectKept,
  };
}

export type ProcessState = ReturnType<typeof useProcessSettings>;

/** What a process prints with a filament of its own choosing, by slot. */
export function filamentUses(values: Values, preset: Record<string, string[]>): Record<string, string[]> {
  if (values.support_filament === undefined) return preset;
  const supports = values.enable_support === "1" || ON(values.raft_layers);
  const active: Record<string, boolean> = {
    support: supports,
    support_interface: supports,
    wall: true,
    sparse_infill: true,
    solid_infill: true,
  };
  const out: Record<string, string[]> = {};
  for (const [use, on] of Object.entries(active)) {
    const slot = parseInt(values[`${use}_filament`] ?? "0", 10);
    // The first is what everything prints with anyway: nothing to tell.
    if (on && (slot > 1 || (slot === 1 && preset[slot]?.includes(use)))) (out[slot] ??= []).push(use);
  }
  if (values.enable_prime_tower === "1") {
    // Which filament the tower takes is not changed here.
    for (const [slot, uses] of Object.entries(preset)) if (uses.includes("wipe_tower")) (out[slot] ??= []).push("wipe_tower");
  }
  return out;
}

/** The button that opens the settings, and what is changed in them. */
export function ProcessSettingsButton({
  state,
  onKeep,
}: {
  state: ProcessState;
  /** Keeps the changes as what the project's files start with; why not, if not. */
  onKeep: (changes: Values) => Promise<string | null>;
}) {
  const { dict } = useI18n();
  const t = dict.lab.settings;
  const [open, setOpen] = useState(false);
  const { data, modified } = state;
  return (
    <div className="flex flex-col gap-1.5">
      <Button size="sm" variant="secondary" className="self-start" isDisabled={!data} onPress={() => setOpen(true)}>
        {!state.ready && !state.error ? <Spinner size="sm" /> : <LuSlidersHorizontal className="size-3.5" aria-hidden />}
        {t.open}
      </Button>
      {state.error && <p className="text-xs text-danger">{state.error}</p>}
      {modified.length > 0 && (
        <ul className="flex flex-col gap-0.5 text-xs">
          {modified.slice(0, 8).map((m) => (
            <li key={m.setting.key} className="flex items-center gap-1.5">
              <span className="size-1.5 shrink-0 rounded-full bg-warning" aria-hidden />
              <span className="min-w-0">
                {m.setting.label}: <span className="font-medium">{shown(m.setting, m.value)}</span>
                {m.origin !== "here" && <span className="text-muted"> · {t.origins[m.origin]}</span>}
              </span>
            </li>
          ))}
          {modified.length > 8 && <li className="text-muted">{t.more.replace("{n}", String(modified.length - 8))}</li>}
        </ul>
      )}
      {data && data.left_out.length > 0 && (
        <p className="text-xs text-muted">{t.leftOut.replace("{names}", data.left_out.join(", "))}</p>
      )}
      <Modal isOpen={open} onOpenChange={setOpen}>
        <Modal.Backdrop>
          <Modal.Container>
            <Modal.Dialog className="sm:max-w-[760px]">
              <Modal.CloseTrigger />
              {open && data && <Panel state={state} data={data} onKeep={onKeep} onClose={() => setOpen(false)} />}
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal>
    </div>
  );
}

function Panel({
  state,
  data,
  onKeep,
  onClose,
}: {
  state: ProcessState;
  data: ProcessSettings;
  onKeep: (changes: Values) => Promise<string | null>;
  onClose: () => void;
}) {
  const { dict } = useI18n();
  const t = dict.lab.settings;
  const tabs = useMemo(() => [...new Set(data.settings.map((s) => s.tab))], [data]);
  const [tab, setTab] = useState(tabs[0]);
  const [query, setQuery] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const [keeping, setKeeping] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { modified, values, changes } = state;
  const by = useMemo(() => new Map(modified.map((m) => [m.setting.key, m])), [modified]);
  const kept =
    Object.keys(data.project).length === modified.length && modified.every((m) => data.project[m.setting.key] === m.value);

  const words = query.trim().toLowerCase();
  const groups = useMemo(() => {
    const out = new Map<string, ProcessSetting[]>();
    for (const s of data.settings) {
      const found = words
        ? `${s.label} ${s.group} ${s.key}`.toLowerCase().includes(words)
        : s.tab === tab && (advanced || !s.advanced || by.has(s.key));
      if (!found) continue;
      const name = words ? `${s.tab} · ${s.group}` : s.group;
      out.set(name, [...(out.get(name) ?? []), s]);
    }
    return [...out];
  }, [data, words, tab, advanced, by]);

  async function keep(next: Values) {
    setKeeping(true);
    const failed = await onKeep(next);
    if (failed === null) state.projectKept(next);
    setError(failed);
    setKeeping(false);
  }

  return (
    <>
      <Modal.Header>
        <Modal.Heading>{t.open}</Modal.Heading>
      </Modal.Header>
      <Modal.Body className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <SearchField value={query} onChange={setQuery} aria-label={t.search} className="min-w-48 flex-1">
            <SearchField.Group>
              <SearchField.SearchIcon />
              <SearchField.Input placeholder={t.search} />
              <SearchField.ClearButton />
            </SearchField.Group>
          </SearchField>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" className="size-4 accent-accent" checked={advanced} onChange={(e) => setAdvanced(e.target.checked)} />
            Advanced
          </label>
        </div>
        {!words && (
          <div role="tablist" aria-label={t.open} className="flex flex-wrap gap-1 border-b border-separator">
            {tabs.map((name) => {
              const n = modified.filter((m) => m.setting.tab === name).length;
              return (
                <button
                  key={name}
                  type="button"
                  role="tab"
                  aria-selected={name === tab}
                  onClick={() => setTab(name)}
                  className={`-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm ${
                    name === tab ? "border-accent font-medium" : "border-transparent text-muted hover:text-foreground"
                  }`}
                >
                  {name}
                  {n > 0 && <span className="rounded-full bg-warning/20 px-1.5 text-xs text-warning">{n}</span>}
                </button>
              );
            })}
          </div>
        )}
        <div className="flex h-[52vh] flex-col gap-5 overflow-y-auto pr-2">
          {groups.length === 0 && <p className="text-sm text-muted">{t.none}</p>}
          {groups.map(([name, settings]) => (
            <section key={name} className="flex flex-col">
              <h3 className="mb-1 text-sm font-semibold">{name}</h3>
              {settings.map((s) => (
                <Row
                  key={s.key}
                  setting={s}
                  value={values[s.key]}
                  change={by.get(s.key) ?? null}
                  applies={s.when.every(([key, given, other]) => given.includes(values[key] ?? "") !== other)}
                  onChange={(v) => state.set(s.key, v)}
                />
              ))}
            </section>
          ))}
        </div>
      </Modal.Body>
      <Modal.Footer className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="ghost" isDisabled={modified.length === 0} onPress={state.revertAll}>
          <LuUndo2 className="size-3.5" aria-hidden /> {t.revertAll}
        </Button>
        <span className="flex-1 text-sm text-danger">{error}</span>
        <Button size="sm" variant="secondary" isPending={keeping} isDisabled={!state.ready || kept} onPress={() => keep(changes)}>
          {kept && modified.length > 0 ? t.kept : modified.length === 0 && !kept ? t.unkeep : t.keep}
        </Button>
        <Button size="sm" onPress={onClose}>
          {t.done}
        </Button>
      </Modal.Footer>
    </>
  );
}

const FIELD = "w-full rounded-md border bg-transparent px-2 py-1 text-sm outline-none focus:border-accent disabled:cursor-not-allowed";

function Row({
  setting: s,
  value,
  change,
  applies,
  onChange,
}: {
  setting: ProcessSetting;
  value: string;
  change: Modified | null;
  /** False when another setting leaves it without effect. */
  applies: boolean;
  onChange: (value: string | null) => void;
}) {
  const { dict } = useI18n();
  const t = dict.lab.settings;
  const id = `setting-${s.key}`;
  const border = change ? "border-warning" : "border-separator";
  return (
    <div className={`grid grid-cols-[1fr_190px_28px] items-center gap-3 rounded-md px-2 py-1 ${change ? "bg-warning/10" : ""} ${applies ? "" : "opacity-50"}`}>
      <label htmlFor={id} className="min-w-0 text-sm">
        <span className={change ? "font-medium" : ""}>{s.label}</span>
        {change && (
          <span className="block text-xs text-muted">
            {[change.origin !== "here" ? t.origins[change.origin] : null, t.preset.replace("{value}", shown(s, s.value))]
              .filter(Boolean)
              .join(" · ")}
          </span>
        )}
      </label>
      {s.kind === "bool" ? (
        <input
          id={id}
          type="checkbox"
          className="size-4 justify-self-start accent-accent"
          checked={value === "1"}
          disabled={!applies}
          onChange={(e) => onChange(e.target.checked ? "1" : "0")}
        />
      ) : s.kind === "choice" ? (
        <select id={id} className={`${FIELD} ${border}`} value={value} disabled={!applies} onChange={(e) => onChange(e.target.value)}>
          {!s.choices.some(([c]) => c === value) && <option value={value}>{value}</option>}
          {s.choices.map(([c, name]) => (
            <option key={c} value={c}>
              {name}
            </option>
          ))}
        </select>
      ) : (
        <NumberField key={value} id={id} setting={s} value={value} border={border} disabled={!applies} onChange={onChange} />
      )}
      {change ? (
        <Button size="sm" variant="ghost" isIconOnly aria-label={`${t.revert}: ${s.label}`} onPress={() => onChange(null)}>
          <LuUndo2 className="size-3.5" />
        </Button>
      ) : (
        <span />
      )}
    </div>
  );
}

function NumberField({
  id,
  setting: s,
  value,
  border,
  disabled,
  onChange,
}: {
  id: string;
  setting: ProcessSetting;
  value: string;
  border: string;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const { dict } = useI18n();
  const t = dict.lab.settings;
  const start = s.kind === "percent" ? value.replace("%", "") : value;
  const [text, setText] = useState(start);
  const next = typed(s, text);
  // Taken when done with, so that "1" on the way to "15" is not.
  const commit = () => {
    if (next === null) setText(start);
    else if (!same(next, value)) onChange(next);
  };
  return (
    <span className="flex flex-col gap-0.5">
      <span className="flex items-center gap-2">
        <input
          id={id}
          inputMode="decimal"
          className={`${FIELD} ${next === null ? "border-danger" : border}`}
          value={text}
          disabled={disabled}
          aria-invalid={next === null}
          onFocus={(e) => e.target.select()}
          onChange={(e) => setText(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()}
        />
        {s.unit && <span className="w-16 shrink-0 text-xs text-muted">{s.unit}</span>}
      </span>
      {next === null && (
        <span className="text-xs text-danger">{t.range.replace("{low}", String(s.low)).replace("{high}", String(s.high))}</span>
      )}
    </span>
  );
}

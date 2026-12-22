"use client";

import {
  Alert,
  Button,
  Card,
  Checkbox,
  Chip,
  ColorArea,
  ColorPicker,
  ColorSlider,
  ColorSwatch,
  ColorSwatchPicker,
  Label,
  ListBox,
  Select,
  Switch,
  Tooltip,
} from "@heroui/react";
import type { KeyboardEvent } from "react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useTransition } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { LuDownload, LuFlaskConical, LuPlus, LuRefreshCw, LuSettings2, LuX } from "react-icons/lu";

import { saveCustomizerDefaultsAction, setCustomizerEnabledAction } from "@/actions/customizer.action";
import { ConfirmDelete } from "@/components/ui/confirm-delete";
import { EditName } from "@/components/ui/edit-name";
import { useI18n } from "@/i18n/provider";
import { formatDateTime } from "@/lib/format";
import { assetUrl, formatBytes } from "@/lib/urls";
import type { CustomizerForm, CustomizerParam, CustomizerRun } from "@/lib/types";

import { MeshPreview } from "./mesh-preview";
import { RunProgress, SLICEABLE } from "./run-progress";

/**
 * The customizer: a form built from a generator's own click options,
 * carried from the desktop app's `web/components/model/customizer.tsx`.
 *
 * **Basic** is the handful of fields the README nominates; **Advanced**
 * is every other option, grouped by flag prefix. Advanced fields stay
 * mounted while hidden, so a value typed there is still part of the
 * order after the view is toggled.
 *
 * A run is queued on the server and polled, never awaited. Everything
 * sent is validated again by the API, which is the trust boundary.
 */

const FIELD =
  "w-full rounded-lg border border-separator bg-transparent px-3 py-2 text-sm outline-none focus:border-accent";

/** A colour the picker can parse. CSS names like "blue" are not one. */
const HEX = /^#[0-9a-fA-F]{6}$/;
const PICKER_FALLBACK = "#cccccc";
const POLL_MS = 1500;

type Values = Record<string, string | string[]>;

function initialValue(param: CustomizerParam): string | string[] {
  if (param.multiple) return param.entries;
  if (param.type === "flag") return param.default === true ? "on" : "";
  return param.default === null || param.default === undefined ? "" : String(param.default);
}

/** A stored run's params back into form state. */
function fromParams(param: CustomizerParam, raw: unknown): string | string[] {
  if (param.multiple) return Array.isArray(raw) ? raw.map(String) : raw == null ? [] : [String(raw)];
  if (param.type === "flag") return raw === true || raw === "on" || raw === "true" ? "on" : "";
  return raw == null ? "" : String(raw);
}

/**
 * Where a field starts: the saved value when there is one the form can
 * still show, else the script's default. A saved font that has since
 * left the catalog falls back rather than showing a blank choice.
 */
function startValue(param: CustomizerParam, saved: Record<string, unknown> | null | undefined): string | string[] {
  if (!saved || !(param.name in saved)) return initialValue(param);
  const value = fromParams(param, saved[param.name]);
  if (param.choices?.length && typeof value === "string" && value !== "") {
    if (!param.choices.some((choice) => String(choice.value) === value)) return initialValue(param);
  }
  return value;
}

function startValues(params: CustomizerParam[], saved: Record<string, unknown> | null | undefined): Values {
  return Object.fromEntries(params.map((param) => [param.name, startValue(param, saved)]));
}

/** What identifies a set of values: the same payload, the same run. */
function signatureOf(payload: Values): string {
  return JSON.stringify(payload, Object.keys(payload).sort());
}

/** From the right, once per gap, as the script reads an entry back. */
function splitEntry(entry: string, parts: number, separator: string): string[] {
  if (parts <= 1 || !separator) return [entry];
  const out: string[] = [];
  let rest = entry;
  for (let i = 0; i < parts - 1; i += 1) {
    const at = rest.lastIndexOf(separator);
    if (at < 0) break;
    out.unshift(rest.slice(at + separator.length));
    rest = rest.slice(0, at);
  }
  out.unshift(rest);
  while (out.length < parts) out.push("");
  return out;
}

/** Trailing empties dropped, so a blank count means the script's default. */
function joinEntry(values: string[], separator: string): string {
  const kept = [...values];
  while (kept.length > 1 && kept[kept.length - 1].trim() === "") kept.pop();
  return kept.join(separator);
}

/** A row somebody added and never filled: its first part is blank. */
function rowIsBlank(cells: string[]): boolean {
  return (cells[0] ?? "").trim() === "";
}

/** The form as sent: unfilled rows are not part of the order. */
function payloadFor(params: CustomizerParam[], values: Values): Values {
  const out: Values = { ...values };
  for (const param of params) {
    const spec = param.multiple;
    const rows = out[param.name];
    if (!spec || !Array.isArray(rows)) continue;
    out[param.name] = rows.filter((row) => !rowIsBlank(splitEntry(row, spec.parts.length, spec.separator)));
  }
  return out;
}

function fileUrl(id: string): string {
  return `/api/customizer-files/${id}`;
}

function baseName(path: string): string {
  return path.slice(path.lastIndexOf("/") + 1);
}

function MultiField({
  param,
  rows,
  onChange,
}: {
  param: CustomizerParam;
  rows: string[];
  onChange: (next: string[]) => void;
}) {
  const { dict } = useI18n();
  // Which box gets the cursor after the next render, as `row:part`: a row
  // added by Enter cannot focus itself from the handler that created it.
  const [focusKey, setFocusKey] = useState<string | null>(null);
  const boxes = useRef(new Map<string, HTMLInputElement | null>());

  useEffect(() => {
    if (!focusKey) return;
    boxes.current.get(focusKey)?.focus();
    setFocusKey(null);
  }, [focusKey, rows.length]);

  const spec = param.multiple;
  if (!spec) return null;

  const cellsOf = (row: number) => splitEntry(rows[row] ?? "", spec.parts.length, spec.separator);

  const setPart = (row: number, part: number, next: string) => {
    const cells = cellsOf(row);
    cells[part] = next;
    const updated = [...rows];
    updated[row] = joinEntry(cells, spec.separator);
    onChange(updated);
  };

  const add = () => {
    onChange([
      ...rows,
      joinEntry(
        spec.parts.map((part) => part.default ?? ""),
        spec.separator,
      ),
    ]);
    setFocusKey(`${rows.length}:0`);
  };

  // Enter adds the next row on the last one and steps down on any other,
  // so a list of names is typed without the mouse.
  const onEnter = (event: KeyboardEvent<HTMLInputElement>, row: number) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    if (row < rows.length - 1) {
      setFocusKey(`${row + 1}:0`);
      return;
    }
    if (rowIsBlank(cellsOf(row))) return;
    add();
  };

  return (
    <div className="flex flex-col gap-2 sm:col-span-2">
      <span className="text-sm font-medium">{param.label}</span>
      {param.help && <span className="text-xs text-muted">{param.help}</span>}
      {rows.length === 0 && spec.empty_label && <span className="text-xs text-muted">{spec.empty_label}</span>}
      {rows.map((row, index) => {
        const cells = splitEntry(row, spec.parts.length, spec.separator);
        return (
          <div key={index} className="flex items-end gap-2">
            {spec.parts.map((part, at) => (
              <label
                key={part.key}
                className={`flex flex-col gap-1 ${part.width === "narrow" ? "w-20 shrink-0" : "flex-1"}`}
              >
                <span className="text-xs text-muted">{part.label}</span>
                {part.type === "choice" ? (
                  <select
                    value={cells[at] ?? ""}
                    onChange={(event) => setPart(index, at, event.target.value)}
                    className={FIELD}
                  >
                    <option value="">{part.placeholder ?? "—"}</option>
                    {(param.choices ?? []).map((choice) => (
                      <option key={String(choice.value)} value={String(choice.value)}>
                        {choice.label}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    ref={(node) => {
                      boxes.current.set(`${index}:${at}`, node);
                    }}
                    type={part.type === "text" ? "text" : "number"}
                    step={part.type === "float" ? "any" : undefined}
                    min={part.type === "integer" ? 1 : undefined}
                    value={cells[at] ?? ""}
                    placeholder={part.placeholder ?? undefined}
                    onChange={(event) => setPart(index, at, event.target.value)}
                    onKeyDown={(event) => onEnter(event, index)}
                    className={FIELD}
                  />
                )}
              </label>
            ))}
            <button
              type="button"
              aria-label={`${dict.customizer.remove} ${param.label} ${index + 1}`}
              onClick={() => onChange(rows.filter((_, at) => at !== index))}
              className="mb-1 rounded-lg border border-separator p-2 text-muted hover:border-accent"
            >
              <LuX className="size-3.5" />
            </button>
          </div>
        );
      })}
      <div>
        <Button size="sm" variant="ghost" onPress={add}>
          <LuPlus className="size-3.5" />
          {spec.add_label}
        </Button>
      </div>
    </div>
  );
}

function ColourField({
  param,
  value,
  onChange,
}: {
  param: CustomizerParam;
  value: string;
  onChange: (next: string) => void;
}) {
  const { dict } = useI18n();
  // The catalog's colours are presets, not a limit: any colour can be ordered.
  const swatch = HEX.test(value) ? value : PICKER_FALLBACK;
  const preset = param.choices?.find((choice) => String(choice.value).toLowerCase() === value.toLowerCase());
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-sm font-medium">{param.label}</span>
      <ColorPicker value={swatch} onChange={(colour) => onChange(colour.toString("hex").toLowerCase())}>
        <ColorPicker.Trigger className="flex items-center gap-2">
          <ColorSwatch size="lg" />
          <Label className="cursor-pointer text-sm">{preset ? preset.label : value ? swatch : "—"}</Label>
        </ColorPicker.Trigger>
        <ColorPicker.Popover className="w-[260px] max-w-[calc(100vw-2rem)]">
          <ColorArea
            aria-label={`${param.label} area`}
            className="h-[150px] w-full"
            colorSpace="hsb"
            xChannel="saturation"
            yChannel="brightness"
          >
            <ColorArea.Thumb />
          </ColorArea>
          <ColorSlider aria-label={`${param.label} hue`} channel="hue" className="gap-1 px-1" colorSpace="hsb">
            <Label>{dict.customizer.hue}</Label>
            <ColorSlider.Output className="text-muted" />
            <ColorSlider.Track>
              <ColorSlider.Thumb />
            </ColorSlider.Track>
          </ColorSlider>
          {param.choices && param.choices.length > 0 && (
            <ColorSwatchPicker className="max-h-[104px] flex-wrap justify-center gap-1 overflow-y-auto px-1" size="xs">
              {param.choices.map((choice) => (
                // The tooltip goes inside the item: the picker builds its
                // collection from its direct children.
                <ColorSwatchPicker.Item
                  key={String(choice.value)}
                  color={String(choice.value)}
                  aria-label={choice.label}
                >
                  <Tooltip delay={150}>
                    <Tooltip.Trigger className="size-full">
                      <ColorSwatchPicker.Swatch />
                    </Tooltip.Trigger>
                    <Tooltip.Content>{choice.label}</Tooltip.Content>
                  </Tooltip>
                </ColorSwatchPicker.Item>
              ))}
            </ColorSwatchPicker>
          )}
        </ColorPicker.Popover>
      </ColorPicker>
      {param.help && <span className="text-xs text-muted">{param.help}</span>}
    </div>
  );
}

/** What the font picker previews: the name being ordered, if any. */
const SampleText = createContext("");

/** The CSS family a catalog font is loaded under on this page. */
function fontFamily(id: string): string {
  return `cz-${id}`;
}

/**
 * @font-face rules for every catalog font the form offers. A browser
 * fetches a face only when something is drawn in it, so the files load
 * as the list is opened, not with the page.
 */
function FontFaces({ params }: { params: CustomizerParam[] }) {
  const rules = new Map<string, string>();
  for (const param of params) {
    if (param.source !== "fonts") continue;
    for (const choice of param.choices ?? []) {
      const id = String(choice.value);
      if (!choice.font_format || rules.has(id)) continue;
      const url = assetUrl({ id, content_hash: choice.content_hash ?? "" });
      rules.set(
        id,
        `@font-face{font-family:"${fontFamily(id)}";src:url("${url}") format("${choice.font_format}");font-display:swap}`,
      );
    }
  }
  if (rules.size === 0) return null;
  return <style>{[...rules.values()].join("\n")}</style>;
}

/**
 * A catalog font, chosen from a list drawn in the fonts themselves, with
 * the name from the form set in the chosen one underneath.
 */
function FontField({
  param,
  value,
  onChange,
}: {
  param: CustomizerParam;
  value: string;
  onChange: (next: string) => void;
}) {
  const { dict } = useI18n();
  const sample = useContext(SampleText);
  const choices = param.choices ?? [];
  const chosen = choices.find((c) => String(c.value) === value);
  const face = (id: string) => ({ fontFamily: `"${fontFamily(id)}", sans-serif` });
  return (
    <div className="flex flex-col gap-1.5">
      <Select
        aria-label={param.label}
        selectedKey={chosen ? value : null}
        placeholder={param.placeholder ?? param.default_hint ?? "—"}
        onSelectionChange={(key) => onChange(key == null ? "" : String(key))}
        className="flex flex-col gap-1.5"
      >
        <Label className="text-sm font-medium">{param.label}</Label>
        <Select.Trigger>
          <Select.Value>
            {chosen ? <span style={face(value)}>{chosen.label}</span> : (param.placeholder ?? "—")}
          </Select.Value>
          <Select.Indicator />
        </Select.Trigger>
        <Select.Popover className="max-h-96">
          <ListBox>
            {choices.map((choice) => {
              const id = String(choice.value);
              return (
                <ListBox.Item key={id} id={id} textValue={choice.label}>
                  <span className="flex w-full items-baseline justify-between gap-3">
                    <span className="text-base" style={face(id)}>
                      {choice.label}
                    </span>
                    {sample && (
                      <span className="truncate text-sm text-muted" style={face(id)}>
                        {sample}
                      </span>
                    )}
                  </span>
                  <ListBox.ItemIndicator />
                </ListBox.Item>
              );
            })}
          </ListBox>
        </Select.Popover>
      </Select>
      {chosen && (
        <div
          className="truncate rounded-lg border border-separator px-3 py-2 text-3xl leading-tight"
          style={face(value)}
          title={dict.customizer.fontPreview}
        >
          {sample || chosen.label}
        </div>
      )}
      {param.help && <span className="text-xs text-muted">{param.help}</span>}
    </div>
  );
}

/**
 * The words being ordered, for the font preview: the first text field
 * that has something in it, or the first row of a list of names.
 */
function sampleOf(params: CustomizerParam[], values: Values): string {
  for (const param of params) {
    if (param.source || param.type !== "text") continue;
    const value = values[param.name];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  for (const param of params) {
    const spec = param.multiple;
    const rows = values[param.name];
    if (!spec || !Array.isArray(rows) || spec.parts[0]?.type !== "text") continue;
    const names = rows.map((row) => splitEntry(row, spec.parts.length, spec.separator)[0].trim()).filter(Boolean);
    if (names.length) return names.join(" ");
  }
  return "";
}

function ParamField({
  param,
  value,
  onChange,
}: {
  param: CustomizerParam;
  value: string;
  onChange: (next: string) => void;
}) {
  const hint = param.help || undefined;
  if (param.type === "flag") {
    return (
      <label className="flex items-start gap-3 py-1">
        <input
          type="checkbox"
          checked={value === "on"}
          onChange={(event) => onChange(event.target.checked ? "on" : "")}
          className="mt-1 size-4 accent-[var(--accent)]"
        />
        <span className="flex flex-col gap-0.5">
          <span className="text-sm font-medium">{param.label}</span>
          {hint && <span className="text-xs text-muted">{hint}</span>}
        </span>
      </label>
    );
  }
  if (param.source === "filaments") return <ColourField param={param} value={value} onChange={onChange} />;
  if (param.source === "fonts") return <FontField param={param} value={value} onChange={onChange} />;
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-sm font-medium">{param.label}</span>
      {param.choices ? (
        <select value={value} onChange={(event) => onChange(event.target.value)} className={FIELD}>
          {/* Not required: leaving it to the script is its own option. */}
          {!param.required && !param.choices.some((c) => String(c.value) === value) && (
            <option value="">{param.placeholder ?? param.default_hint ?? "—"}</option>
          )}
          {param.choices.map((choice) => (
            <option key={String(choice.value)} value={String(choice.value)}>
              {choice.label}
            </option>
          ))}
        </select>
      ) : (
        <input
          type={param.type === "float" || param.type === "integer" ? "number" : "text"}
          step={param.type === "float" ? "any" : undefined}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder={param.placeholder ?? param.default_hint ?? undefined}
          className={FIELD}
        />
      )}
      {hint && <span className="text-xs text-muted">{hint}</span>}
    </label>
  );
}

function Field({
  param,
  value,
  onChange,
}: {
  param: CustomizerParam;
  value: string | string[] | undefined;
  onChange: (next: string | string[]) => void;
}) {
  if (param.multiple) {
    return <MultiField param={param} rows={Array.isArray(value) ? value : []} onChange={onChange} />;
  }
  return <ParamField param={param} value={typeof value === "string" ? value : ""} onChange={onChange} />;
}

function seconds(run: CustomizerRun): string {
  if (!run.started_at || !run.finished_at) return "0.0";
  return ((Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000).toFixed(1);
}

function RunFiles({ run }: { run: CustomizerRun }) {
  const { dict } = useI18n();
  const params = useParams<{ catalog: string }>();
  return (
    <div className="flex flex-wrap gap-2">
      {run.files.map((file) => (
        <span key={file.id} className="inline-flex items-center gap-1">
        <a
          href={fileUrl(file.id)}
          download={baseName(file.rel_path)}
          className="inline-flex items-center gap-2 rounded-lg border border-separator px-3 py-1.5 text-sm hover:border-accent"
        >
          <LuDownload className="size-3.5" />
          {baseName(file.rel_path)}
          <Chip size="sm" variant="soft">
            {formatBytes(file.size_bytes)}
          </Chip>
        </a>
        {SLICEABLE.test(file.rel_path) && params.catalog && (
          <Link
            href={`/${params.catalog}/lab?kind=run&file=${file.id}`}
            className="inline-flex items-center gap-1 rounded-lg border border-separator px-2 py-1.5 text-sm hover:border-accent"
            title={dict.lab.openInLab}
          >
            <LuFlaskConical className="size-3.5" aria-hidden />
            {dict.lab.lab}
          </Link>
        )}
        </span>
      ))}
    </div>
  );
}

function History({
  runs,
  onLoad,
  onDeleted,
  onNamed,
}: {
  runs: CustomizerRun[];
  onLoad: (run: CustomizerRun) => void;
  onDeleted: (id: string) => void;
  onNamed: (run: CustomizerRun) => void;
}) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.customizer;
  const [marked, setMarked] = useState<ReadonlySet<string>>(new Set());
  const deletable = runs.filter((r) => r.status !== "queued" && r.status !== "running");
  // Only what is still there: a marked run may have been deleted by itself.
  const chosen = deletable.filter((r) => marked.has(r.id));
  const mark = (id: string, on: boolean) =>
    setMarked((all) => {
      const next = new Set(all);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const url = (run: CustomizerRun) => `/api/customizer-runs/${run.id}`;
  const deleted = (urls: string[]) => {
    for (const run of runs) if (urls.includes(url(run))) onDeleted(run.id);
  };
  /** What was sliced of them, and how often that was printed. */
  const lost = (some: CustomizerRun[]) => {
    const slices = some.reduce((n, r) => n + r.slices, 0);
    const prints = some.reduce((n, r) => n + r.prints, 0);
    if (slices === 0) return null;
    return (
      <p>
        {(prints > 0 ? t.removePrinted : t.removeSliced)
          .replace("{slices}", String(slices))
          .replace("{prints}", String(prints))}
      </p>
    );
  };
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-muted">
        {t.history} ({runs.length})
      </summary>
      {runs.length === 0 ? (
        <p className="mt-2 text-muted">{t.noHistory}</p>
      ) : (
        <>
          {deletable.length > 1 && (
            <div className="mt-2 flex min-h-9 items-center gap-3 px-2">
              <Checkbox
                isSelected={chosen.length === deletable.length}
                isIndeterminate={chosen.length > 0 && chosen.length < deletable.length}
                onChange={(on) => setMarked(new Set(on ? deletable.map((r) => r.id) : []))}
              >
                <Checkbox.Content>
                  <Checkbox.Control>
                    <Checkbox.Indicator />
                  </Checkbox.Control>
                  <Label className="text-xs">
                    {chosen.length > 0 ? t.marked.replace("{n}", String(chosen.length)) : t.markAll}
                  </Label>
                </Checkbox.Content>
              </Checkbox>
              {chosen.length > 0 && (
                <ConfirmDelete
                  label={t.deleteMarked}
                  text={t.deleteMarked}
                  title={t.removeManyTitle.replace("{n}", String(chosen.length))}
                  urls={chosen.map(url)}
                  onDeleted={deleted}
                  className="ml-auto"
                >
                  {lost(chosen)}
                  <p>{t.removeBody}</p>
                </ConfirmDelete>
              )}
            </div>
          )}
          <ul className="mt-2 flex flex-col gap-2">
            {runs.map((run) => (
              <li key={run.id} className="flex flex-col gap-1 rounded-lg border border-separator p-2">
                <div className="flex flex-wrap items-center gap-2">
                  {deletable.length > 1 && deletable.includes(run) && (
                    <Checkbox
                      aria-label={`${t.mark}: ${formatDateTime(run.created_at, { locale, timeZone })}`}
                      isSelected={marked.has(run.id)}
                      onChange={(on) => mark(run.id, on)}
                    >
                      <Checkbox.Content>
                        <Checkbox.Control>
                          <Checkbox.Indicator />
                        </Checkbox.Control>
                      </Checkbox.Content>
                    </Checkbox>
                  )}
                  <Chip size="sm" variant={run.status === "failed" ? "secondary" : "soft"}>
                    {run.expired ? t.expired : (t.status[run.status] ?? run.status)}
                  </Chip>
                  <span className="text-xs text-muted">
                    {formatDateTime(run.created_at, { locale, timeZone })}
                    {run.requested_by ? ` · ${t.by.replace("{who}", run.requested_by)}` : ""}
                  </span>
                  <Button size="sm" variant="ghost" className="ml-auto" onPress={() => onLoad(run)}>
                    {t.load}
                  </Button>
                  {deletable.includes(run) && (
                    <ConfirmDelete
                      label={`${t.deleteRun}: ${formatDateTime(run.created_at, { locale, timeZone })}`}
                      title={t.removeTitle}
                      urls={[url(run)]}
                      onDeleted={deleted}
                    >
                      <p className="font-medium">
                        {run.name ||
                          run.files.map((f) => baseName(f.rel_path)).join(", ") ||
                          formatDateTime(run.created_at, { locale, timeZone })}
                      </p>
                      {lost([run])}
                      <p>{t.removeBody}</p>
                    </ConfirmDelete>
                  )}
                </div>
                <EditName name={run.name} url={url(run)} onSaved={onNamed} />
                <code className="truncate text-xs text-muted" title={run.argv.join(" ")}>
                  {run.argv.join(" ") || "—"}
                </code>
                {run.status === "done" && !run.expired && <RunFiles run={run} />}
              </li>
            ))}
          </ul>
        </>
      )}
    </details>
  );
}

export function Customizer({
  projectId,
  form: initialForm,
  runs: initialRuns,
}: {
  projectId: string;
  form: CustomizerForm;
  runs: CustomizerRun[];
}) {
  const { dict } = useI18n();
  const t = dict.customizer;
  const router = useRouter();
  const { catalog: slug } = useParams<{ catalog: string }>();
  const [form, setForm] = useState(initialForm);
  const { basic, advanced } = form;
  const allParams = useMemo(() => [...basic, ...advanced.flatMap((group) => group.params)], [basic, advanced]);

  const [values, setValues] = useState<Values>(() => startValues(allParams, initialForm.saved));
  // The saved values' signature, to tell whether the form still matches them.
  const [savedSignature, setSavedSignature] = useState<string | null>(() =>
    initialForm.saved ? signatureOf(payloadFor(allParams, startValues(allParams, initialForm.saved))) : null,
  );
  const [saving, startSaving] = useTransition();
  // The values a finished generation was built from, offered as the
  // default until saved, declined or edited away.
  const [offerSave, setOfferSave] = useState<string | null>(null);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [run, setRun] = useState<CustomizerRun | null>(null);
  const [history, setHistory] = useState(initialRuns);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [shown, setShown] = useState(0);
  const [switching, startSwitch] = useTransition();
  // What the result on screen was built from, so the form can say when
  // the preview no longer describes it.
  const [generatedFor, setGeneratedFor] = useState<string | null>(null);

  const payload = useMemo(() => payloadFor(allParams, values), [allParams, values]);
  const sample = useMemo(() => sampleOf(allParams, values), [allParams, values]);
  const signature = useMemo(() => signatureOf(payload), [payload]);

  const setValue = useCallback(
    (name: string, next: string | string[]) => {
      setValues((current) => {
        const updated = { ...current, [name]: next };
        if (typeof next !== "string") return updated;
        // Fields whose default follows this one move with it, overwriting
        // what was typed: a stale revision letter gets engraved on parts.
        for (const dependent of allParams) {
          if (dependent.depends_on?.name !== name) continue;
          const mapped = dependent.depends_on.map[next];
          updated[dependent.name] = mapped === undefined ? "" : String(mapped);
        }
        return updated;
      });
    },
    [allParams],
  );

  const remember = useCallback((next: CustomizerRun) => {
    setRun(next);
    setHistory((list) => [next, ...list.filter((r) => r.id !== next.id)].slice(0, 20));
  }, []);

  useEffect(() => {
    if (!run || (run.status !== "queued" && run.status !== "running")) return;
    const id = run.id;
    const timer = setInterval(async () => {
      const response = await fetch(`/api/customizer-runs/${id}`, { cache: "no-store" });
      if (response.ok) remember(await response.json());
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [run, remember]);

  /** Queue a run; with ``inLab``, follow it from the Lab instead of here. */
  async function generate(inLab = false) {
    setError(null);
    setStarting(true);
    try {
      const response = await fetch(`/api/projects/${projectId}/customizer/runs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ params: payload }),
      });
      const body = await response.json();
      if (!response.ok) {
        setError(body?.error?.message ?? dict.errors.generic);
        return;
      }
      if (inLab) {
        router.push(`/${slug}/lab?run=${(body as CustomizerRun).id}`);
        return;
      }
      setShown(0);
      setGeneratedFor(signature);
      remember(body as CustomizerRun);
    } catch {
      setError(t.unreachable);
    } finally {
      setStarting(false);
    }
  }

  function named(next: CustomizerRun) {
    setHistory((list) => list.map((r) => (r.id === next.id ? { ...r, name: next.name } : r)));
  }

  function forget(id: string) {
    setHistory((list) => list.filter((r) => r.id !== id));
    if (run?.id === id) {
      setRun(null); // its preview has nothing left to show
      setGeneratedFor(null);
    }
  }

  function load(past: CustomizerRun) {
    setValues(
      Object.fromEntries(
        allParams.map((p) => [p.name, p.name in past.params ? fromParams(p, past.params[p.name]) : initialValue(p)]),
      ),
    );
    setRun(past);
    setShown(0);
    setGeneratedFor(null);
  }

  useEffect(() => {
    if (run?.status === "done" && generatedFor !== null) setOfferSave(generatedFor);
  }, [run?.status, generatedFor]);

  function saveDefaults() {
    setError(null);
    startSaving(async () => {
      const result = await saveCustomizerDefaultsAction(projectId, payload);
      if (result.form) {
        setForm(result.form);
        setSavedSignature(signature);
        setOfferSave(null);
      } else if (result.error) setError(result.error);
    });
  }

  function forgetDefaults() {
    setError(null);
    startSaving(async () => {
      const result = await saveCustomizerDefaultsAction(projectId, null);
      if (result.form) {
        setForm(result.form);
        setSavedSignature(null);
        setValues(startValues(allParams, null));
      } else if (result.error) setError(result.error);
    });
  }

  function toggleEnabled() {
    startSwitch(async () => {
      const result = await setCustomizerEnabledAction(projectId, !form.enabled);
      if (result.form) setForm(result.form);
      else if (result.error) setError(result.error);
    });
  }

  const busy = starting || run?.status === "queued" || run?.status === "running";
  // A generator may write several prints (a barrel and its cap): one
  // button per 3MF, so none is hidden behind the first.
  const previews = run?.status === "done" && !run.expired ? run.files.filter((f) => f.rel_path.endsWith(".3mf")) : [];
  const preview = previews[shown] ?? previews[0];
  const stale = run?.status === "done" && generatedFor !== null && generatedFor !== signature;
  const loaded = run !== null && generatedFor === null && run.status === "done";

  const header = (
    <Card.Header className="flex flex-row items-center justify-between gap-4">
      <Card.Title className="flex items-center gap-2">
        <LuSettings2 className="size-4" aria-hidden /> {t.title}
      </Card.Title>
      <div className="flex items-center gap-3">
        {form.enabled && form.available && (
          <Switch
            isSelected={showAdvanced}
            onChange={setShowAdvanced}
            className="flex flex-row items-center gap-2 text-sm"
          >
            <span className={showAdvanced ? "font-medium" : "text-muted"}>{t.advanced}</span>
            <Switch.Content>
              <Switch.Control>
                <Switch.Thumb />
              </Switch.Control>
            </Switch.Content>
          </Switch>
        )}
        <Button size="sm" variant="ghost" onPress={toggleEnabled} isPending={switching}>
          {form.enabled ? t.disable : t.enable}
        </Button>
      </div>
    </Card.Header>
  );

  if (!form.enabled || !form.available) {
    return (
      <Card>
        {header}
        <Card.Content className="flex flex-col gap-3">
          <p className="text-sm text-muted">{form.enabled ? (form.error ?? t.unavailable) : t.disabled}</p>
          {error && <p className="text-sm text-danger">{error}</p>}
          <History runs={history} onLoad={load} onDeleted={forget} onNamed={named} />
        </Card.Content>
      </Card>
    );
  }

  return (
    <SampleText.Provider value={sample}>
      <Card>
        <FontFaces params={allParams} />
        {header}
        <Card.Content className="flex flex-col gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            {basic.map((param) => (
              <Field
                key={param.name}
                param={param}
                value={values[param.name]}
                onChange={(next) => setValue(param.name, next)}
              />
            ))}
          </div>

          <div className={showAdvanced ? "flex flex-col gap-5" : "hidden"}>
            {advanced.map((group) => (
              <fieldset key={group.title} className="flex flex-col gap-3">
                <legend className="text-xs font-semibold uppercase tracking-wide text-muted">{group.title}</legend>
                <div className="grid gap-4 sm:grid-cols-2">
                  {group.params.map((param) => (
                    <Field
                      key={param.name}
                      param={param}
                      value={values[param.name]}
                      onChange={(next) => setValue(param.name, next)}
                    />
                  ))}
                </div>
              </fieldset>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button onPress={() => generate()} isPending={busy}>
              {busy ? t.generating : stale ? t.regenerate : t.generate}
            </Button>
            <Button variant="secondary" onPress={() => generate(true)} isDisabled={busy}>
              <LuFlaskConical className="size-4" aria-hidden />
              {t.generateInLab}
            </Button>
            {stale ? (
              <span className="text-sm font-medium text-accent">{t.stale}</span>
            ) : (
              run?.status === "done" &&
              !loaded && (
                <span className="text-sm text-muted">
                  {run.cache_hit ? t.cached : t.doneIn.replace("{s}", seconds(run))}
                </span>
              )
            )}
            <span className="ml-auto flex items-center gap-2">
              {savedSignature === signature ? (
                <span className="text-sm text-muted">{t.savedDefaults}</span>
              ) : (
                <Button size="sm" variant="secondary" onPress={saveDefaults} isPending={saving}>
                  {t.saveDefaults}
                </Button>
              )}
              {savedSignature !== null && (
                <Button size="sm" variant="ghost" onPress={forgetDefaults} isDisabled={saving}>
                  {t.forgetDefaults}
                </Button>
              )}
            </span>
          </div>

          {offerSave !== null && offerSave === signature && savedSignature !== signature && (
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-separator px-3 py-2">
              <span className="text-sm">{t.offerSave}</span>
              <span className="ml-auto flex gap-2">
                <Button size="sm" onPress={saveDefaults} isPending={saving}>
                  {t.offerSaveYes}
                </Button>
                <Button size="sm" variant="ghost" onPress={() => setOfferSave(null)} isDisabled={saving}>
                  {t.offerSaveNo}
                </Button>
              </span>
            </div>
          )}

          {run && (run.status === "queued" || run.status === "running") && <RunProgress run={run} />}

          {error && (
            <Alert status="danger">
              <Alert.Indicator />
              <Alert.Content>
                <Alert.Description>{error}</Alert.Description>
              </Alert.Content>
            </Alert>
          )}

          {run?.status === "failed" && run.error && (
            <Alert status="danger">
              <Alert.Indicator />
              <Alert.Content>
                <Alert.Title>{t.refused}</Alert.Title>
                {/* The scripts say exactly what is wrong; shown as written. */}
                <Alert.Description className="whitespace-pre-wrap">{run.error}</Alert.Description>
              </Alert.Content>
            </Alert>
          )}
          {run?.status === "failed" && run.log_tail && (
            <pre className="max-h-40 overflow-auto rounded-lg border border-separator p-3 text-xs">
              {run.log_tail.split("\n").slice(-15).join("\n")}
            </pre>
          )}

          {run?.status === "done" && !run.expired && (
            <div className="flex flex-col gap-4">
              {previews.length > 1 && (
                <div className="flex flex-wrap gap-2">
                  {previews.map((file, index) => {
                    const stem = baseName(file.rel_path).replace(/\.3mf$/, "");
                    const dash = stem.lastIndexOf("-");
                    return (
                      <Button
                        key={file.id}
                        size="sm"
                        variant={index === shown ? "primary" : "ghost"}
                        onPress={() => setShown(index)}
                      >
                        {dash > 0 ? stem.slice(dash + 1) : stem}
                      </Button>
                    );
                  })}
                </div>
              )}
              {preview && (
                <div className="relative">
                  <div className={stale ? "opacity-40 transition-opacity" : undefined}>
                    <MeshPreview
                      url={fileUrl(preview.id)}
                      labels={{ loading: t.previewLoading, failed: t.previewFailed }}
                    />
                  </div>
                  {stale && (
                    <div className="absolute inset-0 grid place-items-center rounded-xl bg-background/60 backdrop-blur-[1px]">
                      <div className="flex flex-col items-center gap-2 px-4 text-center">
                        <p className="text-sm font-medium">{t.previous}</p>
                        <p className="max-w-xs text-xs text-muted">{t.previousBody}</p>
                        <Button size="sm" onPress={() => generate()} isPending={busy}>
                          <LuRefreshCw className="size-3.5" />
                          {t.regenerate}
                        </Button>
                      </div>
                    </div>
                  )}
                </div>
              )}
              {stale && <p className="text-xs text-muted">{t.filesPrevious}</p>}
              <RunFiles run={run} />
            </div>
          )}

          <History runs={history} onLoad={load} onDeleted={forget} onNamed={named} />
        </Card.Content>
      </Card>
    </SampleText.Provider>
  );
}

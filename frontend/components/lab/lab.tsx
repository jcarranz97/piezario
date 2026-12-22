"use client";

import { Alert, Button, Card, Chip, ComboBox, Input, Label, ListBox, SearchField, Select, Spinner } from "@heroui/react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { LuArrowLeft, LuDownload, LuFlaskConical, LuLayers, LuRefreshCw, LuSlice, LuStar } from "react-icons/lu";

import { SendPrint } from "@/components/printers/send-print";
import { useI18n } from "@/i18n/provider";
import type { LabFile, LabSource, SliceJob, SlicerFamily, SlicerPreset, SlicerPresets, Spool } from "@/lib/types";
import type { ModelPlate } from "@/lib/model-file";
import { loadModel, loadPlate } from "@/lib/plate-paths";
import { modelThumbnail, plateThumbnail } from "@/lib/plate-thumbnail";
import { toolColor } from "@/lib/toolpath-mesh";
import { formatBytes, labUrl, projectUrl } from "@/lib/urls";

import { GcodeViewer } from "./gcode-viewer";
import { AllPlates, duration, PlateStats } from "./plate-stats";
import { ModelViewer } from "./model-viewer";
import { ALL_PLATES, PlateStrip } from "./plate-strip";
import { filamentUses, ProcessSettingsButton, useProcessSettings } from "./process-settings";
import { INNER_CARD, PrintedBadge, SliceChanges, SliceHistory, SaveSlice, SliceNotes } from "./slice-history";

const API = "/api/slicing";

async function getJson<T>(path: string): Promise<T> {
  const r = await fetch(`${API}/${path}`, { cache: "no-store" });
  const body = await r.json().catch(() => null);
  if (!r.ok) throw new Error(body?.error?.message ?? `HTTP ${r.status}`);
  return body as T;
}

/** The Lab (FR-304 to FR-306): open a file, choose presets, slice, look. */
export function Lab({
  catalogId,
  slug,
  kind,
  fileId,
}: {
  catalogId: string;
  slug: string;
  kind: "project" | "run" | null;
  fileId: string | null;
}) {
  if (!kind || !fileId) return <Picker catalogId={catalogId} slug={slug} />;
  return <Workbench key={`${kind}:${fileId}`} catalogId={catalogId} slug={slug} kind={kind} fileId={fileId} />;
}

// --------------------------------------------------------------------------
// No file yet: pick one, or reopen a recent slice.
// --------------------------------------------------------------------------

function Picker({ catalogId, slug }: { catalogId: string; slug: string }) {
  const { dict } = useI18n();
  const t = dict.lab;
  const [query, setQuery] = useState("");
  const [files, setFiles] = useState<LabFile[] | null>(null);
  const [recent, setRecent] = useState<SliceJob[]>([]);

  useEffect(() => {
    getJson<SliceJob[]>(`catalogs/${catalogId}/lab/slices`).then(setRecent).catch(() => setRecent([]));
  }, [catalogId]);

  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      const q = query.trim() ? `?q=${encodeURIComponent(query.trim())}` : "";
      getJson<LabFile[]>(`catalogs/${catalogId}/lab/files${q}`)
        .then((f) => live && setFiles(f))
        .catch(() => live && setFiles([]));
    }, 200);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [catalogId, query]);

  return (
    <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
      <Card>
        <Card.Header>
          <Card.Title className="flex items-center gap-2">
            <LuFlaskConical aria-hidden /> {t.openTitle}
          </Card.Title>
          <Card.Description>{t.openHelp}</Card.Description>
        </Card.Header>
        <Card.Content className="flex flex-col gap-3">
          <SearchField value={query} onChange={setQuery} aria-label={t.search}>
            <SearchField.Group>
              <SearchField.SearchIcon />
              <SearchField.Input placeholder={t.search} />
              <SearchField.ClearButton />
            </SearchField.Group>
          </SearchField>
          {files === null ? (
            <Spinner size="sm" />
          ) : files.length === 0 ? (
            <p className="text-sm text-muted">{t.noFiles}</p>
          ) : (
            <ul className="flex max-h-[520px] flex-col overflow-auto">
              {files.map((f) => (
                <li key={f.id}>
                  <Link
                    href={labUrl(slug, f.kind, f.id)}
                    className="flex items-center gap-3 rounded-md px-2 py-1.5 text-sm hover:bg-default"
                  >
                    <LuLayers className="size-4 shrink-0 text-muted" aria-hidden />
                    <span className="min-w-0 flex-1 truncate">
                      <span className="font-medium">{f.project_title}</span>
                      <span className="text-muted"> · {f.rel_path}</span>
                    </span>
                    <span className="shrink-0 text-xs text-muted">{formatBytes(f.size_bytes)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card.Content>
      </Card>
      <Card>
        <Card.Header>
          <Card.Title>{t.recent}</Card.Title>
        </Card.Header>
        <Card.Content>
          {recent.length === 0 ? (
            <p className="text-sm text-muted">{t.noRecent}</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {recent.map((s) => (
                <li key={s.id}>
                  {s.file_kind && s.file_id ? (
                    <Link
                      href={labUrl(slug, s.file_kind, s.file_id, { id: s.id })}
                      className="flex flex-col rounded-md px-2 py-1.5 text-sm hover:bg-default"
                    >
                      <SliceTitle job={s} />
                    </Link>
                  ) : (
                    <div className="flex flex-col px-2 py-1.5 text-sm">
                      <SliceTitle job={s} />
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card.Content>
      </Card>
    </div>
  );
}

function SliceTitle({ job }: { job: SliceJob }) {
  const { dict } = useI18n();
  const t = dict.lab;
  return (
    <>
      <span className="flex items-center gap-2">
        <span className="truncate font-medium">{job.name ?? job.input_name}</span>
        <Chip size="sm" variant={job.status === "failed" ? "secondary" : "soft"}>
          {t.status[job.status]}
        </Chip>
        <PrintedBadge prints={job.prints} />
      </span>
      <span className="truncate text-xs text-muted">
        {[job.name ? job.input_name : null, job.project_title, job.presets.process.name].filter(Boolean).join(" · ")}
      </span>
      {job.summary?.seconds != null && (
        <span className="text-xs text-muted">
          {duration(job.summary.seconds)}
          {job.summary.grams != null ? ` · ${job.summary.grams.toFixed(1)} g` : ""}
        </span>
      )}
    </>
  );
}

// --------------------------------------------------------------------------
// A file is open.
// --------------------------------------------------------------------------

/**
 * Whether the page is used with a finger. A list searched by typing does not
 * survive there: the keyboard comes up, the page moves and the list closes.
 */
function useTouch(): boolean {
  return useSyncExternalStore(
    (changed) => {
      const coarse = window.matchMedia("(pointer: coarse)");
      coarse.addEventListener("change", changed);
      return () => coarse.removeEventListener("change", changed);
    },
    () => window.matchMedia("(pointer: coarse)").matches,
    () => false,
  );
}

function Swatch({ color }: { color?: string | null }) {
  if (color === undefined) return null;
  return (
    <span
      className="inline-block size-3 rounded-full border border-separator"
      style={{ backgroundColor: color ?? "transparent" }}
      aria-hidden
    />
  );
}

function PresetPicker({
  label,
  items,
  value,
  onChange,
  disabled,
  color,
}: {
  label: string;
  items: SlicerPreset[];
  value: string | null;
  onChange: (ref: string | null) => void;
  disabled?: boolean;
  color?: string | null;
}) {
  const { dict } = useI18n();
  const touch = useTouch();
  if (touch) {
    return (
      <label className="flex flex-col gap-1 text-xs font-medium text-muted">
        <span className="flex items-center gap-1.5">
          <Swatch color={color} />
          {label}
        </span>
        {/* 16 px, or an iPhone zooms the page in. */}
        <select
          value={value ?? ""}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value || null)}
          className="w-full truncate rounded-xl border border-separator bg-transparent px-3 py-2.5 text-base font-normal text-foreground outline-none focus:border-accent disabled:opacity-50"
        >
          {!items.some((i) => i.ref === value) && (
            <option value="" disabled>
              {dict.lab.choose}
            </option>
          )}
          {items.map((i) => (
            <option key={i.ref} value={i.ref}>
              {i.source === "catalog" ? `${i.name} · ${dict.lab.catalogPreset}` : i.name}
            </option>
          ))}
        </select>
      </label>
    );
  }
  return (
    <ComboBox
      selectedKey={value}
      onSelectionChange={(key) => onChange(key == null ? null : String(key))}
      items={items}
      isDisabled={disabled}
      menuTrigger="focus"
      className="flex flex-col gap-1"
      fullWidth
    >
      <Label className="flex items-center gap-1.5 text-xs font-medium text-muted">
        <Swatch color={color} />
        {label}
      </Label>
      <ComboBox.InputGroup>
        <Input autoComplete="off" placeholder={dict.lab.choose} />
        <ComboBox.Trigger />
      </ComboBox.InputGroup>
      <ComboBox.Popover className="max-h-96">
        <ListBox>
          {(item: SlicerPreset) => (
            <ListBox.Item id={item.ref} textValue={item.name}>
              <span className="flex w-full items-center justify-between gap-2">
                <span className="truncate">{item.name}</span>
                {item.source === "catalog" && (
                  <Chip size="sm" variant="soft">
                    {dict.lab.catalogPreset}
                  </Chip>
                )}
              </span>
              <ListBox.ItemIndicator />
            </ListBox.Item>
          )}
        </ListBox>
      </ComboBox.Popover>
    </ComboBox>
  );
}

type Level = "project" | "catalog";

/**
 * Where a preset is the default, each a switch: for this project, or for
 * every project of the catalog without its own.
 */
function DefaultFor({ is, onChange }: { is: Record<Level, boolean>; onChange: (level: Level, on: boolean) => void }) {
  const { dict } = useI18n();
  const t = dict.lab.defaults;
  return (
    <div className="-mt-1 flex items-center gap-3 text-xs text-muted">
      {t.label}
      {(["project", "catalog"] as const).map((level) => (
        <button
          key={level}
          type="button"
          aria-pressed={is[level]}
          title={level === "project" ? t.projectHelp : t.catalogHelp}
          onClick={() => onChange(level, !is[level])}
          className={`flex items-center gap-1 hover:text-foreground ${is[level] ? "font-medium text-foreground" : ""}`}
        >
          <LuStar className={`size-3.5 ${is[level] ? "fill-current text-accent" : ""}`} aria-hidden />
          {t[level]}
        </button>
      ))}
    </div>
  );
}

function sameMaterial(a: string, b: unknown): boolean {
  return a.trim().toUpperCase() === String(b ?? "").trim().toUpperCase();
}

/** Which spool of the inventory a slot prints with: its colour and price. */
function SpoolPicker({
  label,
  spools,
  value,
  material,
  onChange,
}: {
  label: string;
  spools: Spool[];
  value: Spool | null;
  material: unknown;
  onChange: (index: number | null) => void;
}) {
  const { dict } = useI18n();
  const t = dict.lab;
  const clash = Boolean(value?.material && material && !sameMaterial(value.material, material));
  return (
    <div className="-mt-2 flex flex-col gap-1 text-xs">
      <select
        aria-label={label}
        title={label}
        value={value ? spools.indexOf(value) : ""}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
        className="w-full rounded-lg border border-separator bg-transparent px-2 py-1.5 outline-none focus:border-accent"
      >
        <option value="">{t.noSpool}</option>
        {spools.map((s, i) => (
          <option key={`${s.filament_id}:${s.color}`} value={i}>
            {[s.name, s.color].filter(Boolean).join(" · ")}
          </option>
        ))}
      </select>
      {clash && (
        <span className="text-warning">
          {t.spoolMaterial.replace("{spool}", String(value?.material)).replace("{preset}", String(material))}
        </span>
      )}
    </div>
  );
}

function Workbench({
  catalogId,
  slug,
  kind,
  fileId,
}: {
  catalogId: string;
  slug: string;
  kind: "project" | "run";
  fileId: string;
}) {
  const { dict } = useI18n();
  const t = dict.lab;
  const router = useRouter();
  const [source, setSource] = useState<LabSource | null>(null);
  const [families, setFamilies] = useState<SlicerFamily[]>([]);
  const [family, setFamily] = useState<string | null>(null);
  const [machine, setMachine] = useState<string | null>(null);
  const [process, setProcess] = useState<string | null>(null);
  const [filaments, setFilaments] = useState<(string | null)[]>([]);
  const [machines, setMachines] = useState<SlicerPreset[] | null>(null);
  const [presets, setPresets] = useState<SlicerPresets | null>(null);
  const [job, setJob] = useState<SliceJob | null>(null);
  const [history, setHistory] = useState<SliceJob[]>([]);
  const [plate, setPlate] = useState<string | null>(null);
  const [view, setView] = useState<"model" | "gcode">("model");
  const [model, setModel] = useState<ModelPlate[] | null>(null);
  const [modelFailed, setModelFailed] = useState(false);
  const [modelPlateId, setModelPlateId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [spools, setSpools] = useState<Spool[]>([]);
  // By slot: a spool's place in the list, or null for none on purpose.
  const [picked, setPicked] = useState<Record<number, number | null>>({});
  // The slice a link opened, whose settings the pickers start from.
  const [reopened, setReopened] = useState<SliceJob | null>(null);
  // Which pickers were changed by hand: a default does not undo that.
  const touched = useRef(new Set<string>());

  const refreshHistory = useCallback(() => {
    getJson<SliceJob[]>(`lab/slices?kind=${kind}&file_id=${fileId}`)
      .then(setHistory)
      .catch(() => setHistory([]));
  }, [kind, fileId]);

  // The file, the slicers, what the file asks for, and its last slice.
  useEffect(() => {
    let live = true;
    Promise.all([
      getJson<LabSource>(`lab/source?kind=${kind}&file_id=${fileId}`),
      getJson<SlicerFamily[]>("slicers"),
      getJson<SliceJob[]>(`lab/slices?kind=${kind}&file_id=${fileId}`),
    ])
      .then(async ([src, fams, past]) => {
        const wanted = new URLSearchParams(window.location.search).get("slice");
        // Earlier slices are offered, not opened: the part comes first. One
        // asked for by its link may be older than those listed.
        const asked = !wanted
          ? null
          : (past.find((p) => p.id === wanted) ??
            (await getJson<SliceJob>(`slices/${encodeURIComponent(wanted)}`).catch(() => null)));
        const opened = asked?.file_id === fileId ? asked : null;
        if (!live) return;
        setSource(src);
        const active = fams.filter((f) => f.active);
        setFamilies(active);
        setHistory(past);
        setJob(opened);
        const used = opened?.presets;
        if (used && active.some((f) => f.key === opened.family) && used.filaments.length >= src.filaments.length) {
          // Its settings, to change from there; no default takes their place.
          touched.current.add("process");
          // One more than the file's, if the supports had their own.
          used.filaments.forEach((_, i) => touched.current.add(`filament-${i + 1}`));
          setFamily(opened.family);
          setMachine(used.machine.ref);
          setProcess(used.process.ref);
          setFilaments(used.filaments.map((f) => f.ref));
          setReopened(opened);
          return;
        }
        setFamily(src.family ?? active[0]?.key ?? null);
        setMachine(src.machine);
        setProcess(src.process);
        setFilaments(src.filaments);
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [kind, fileId]);

  // The spools it was sliced with, once both are here.
  useEffect(() => {
    if (!reopened || spools.length === 0) return;
    const used = reopened.presets.filaments.map(({ spool }) => {
      const at = spool ? spools.findIndex((s) => s.name === spool.name && s.color === spool.color) : -1;
      return at < 0 ? null : at;
    });
    setPicked((all) => ({ ...Object.fromEntries(used.map((n, i) => [i, n])), ...all }));
  }, [reopened, spools]);

  useEffect(() => {
    getJson<Spool[]>(`catalogs/${catalogId}/slicing/spools`)
      .then(setSpools)
      .catch(() => setSpools([])); // slicing does not depend on them
  }, [catalogId]);

  // The family's machines.
  useEffect(() => {
    if (!family) return;
    let live = true;
    getJson<SlicerPresets>(`catalogs/${catalogId}/slicing/presets?family=${family}`)
      .then((p) => {
        if (!live) return;
        setMachines(p.machines);
        // A file may ask for a printer the catalog does not offer; and the
        // only printer there is needs no choosing.
        const only = p.machines.length === 1 ? p.machines[0].ref : null;
        setMachine((cur) => (cur && p.machines.some((m) => m.ref === cur) ? cur : only));
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [catalogId, family]);

  // What suits the chosen machine.
  useEffect(() => {
    if (!family || !machine || !source) {
      setPresets(null);
      return;
    }
    // A reply for a printer since changed must not land on the new one.
    let live = true;
    getJson<SlicerPresets>(
      `catalogs/${catalogId}/slicing/presets?family=${family}&machine=${encodeURIComponent(machine)}&project=${source.file.project_id}`,
    )
      .then((p) => {
        if (!live) return;
        setPresets(p);
        // What was picked here, then the project's default, then what the
        // file names, then the README, then the catalog's default.
        const own = touched.current.has("process") ? null : p.project_process;
        setProcess((cur) => own ?? (cur && p.processes.some((x) => x.ref === cur) ? cur : (p.readme_process ?? p.default_process ?? p.processes[0]?.ref ?? null)));
        setFilaments((cur) =>
          cur.map((f, i) => {
            const slot = source.slots[i]?.slot ?? i + 1;
            const ownFilament = p.project_filaments[String(slot)];
            if (ownFilament && !touched.current.has(`filament-${slot}`)) return ownFilament;
            if (f && p.filaments.some((x) => x.ref === f)) return f;
            const type = source.slots[i]?.type;
            // The catalog's default, unless the file asks for another material.
            const preferred = p.filaments.find((x) => x.ref === (p.readme_filament ?? p.default_filament));
            if (preferred && (!type || preferred.facts.type === type)) return preferred.ref;
            const match = p.filaments.find((x) => type && x.facts.type === type) ?? preferred ?? p.filaments[0];
            return match?.ref ?? null;
          }),
        );
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [catalogId, family, machine, source]);

  // Poll a slice until it settles.
  useEffect(() => {
    if (!job || (job.status !== "queued" && job.status !== "running")) return;
    const timer = setTimeout(() => {
      getJson<SliceJob>(`slices/${job.id}`)
        .then((next) => {
          setJob(next);
          if (next.status === "done" || next.status === "failed") refreshHistory();
        })
        .catch(() => undefined);
    }, 1500);
    return () => clearTimeout(timer);
  }, [job, refreshHistory]);

  // Keyed by the files, not the job: polling hands over a new job each time.
  const files = job?.files;
  const jobId = job?.id;
  const plates = useMemo(
    () => (files ?? []).filter((f) => f.plate !== null).sort((a, b) => (a.plate ?? 0) - (b.plate ?? 0)),
    [files],
  );
  const download = job?.files.find((f) => f.plate === null) ?? null;
  // A slice opens on what it will print; without one there is the part.
  useEffect(() => {
    const at = new URLSearchParams(window.location.search);
    const wanted = at.get("slice") === jobId ? Number(at.get("plate")) : 0;
    setPlate((plates.find((p) => p.plate === wanted) ?? plates[0])?.id ?? null);
    setView(plates.length > 0 ? "gcode" : "model");
  }, [plates, jobId]);

  // The part itself, plate by plate.
  const fileName = source?.file.name;
  useEffect(() => {
    if (!fileName) return;
    let live = true;
    loadModel(kind, fileId, fileName)
      .then((m) => live && setModel(m))
      .catch(() => live && setModelFailed(true));
    return () => {
      live = false;
    };
  }, [kind, fileId, fileName]);
  const modelPlates = useMemo(
    () =>
      (model ?? []).map((m) => ({
        id: `model:${fileId}:${m.plate}`,
        plate: m.plate,
        names: m.names,
        model: m,
        picture: async (colors: (string | null)[]) => modelThumbnail(m, colors),
      })),
    [model, fileId],
  );
  const modelPlate = modelPlates.find((p) => p.id === modelPlateId) ?? modelPlates[0];
  const plateStats = job?.plates;
  const slicedPlates = useMemo(
    () =>
      plates.map((p) => ({
        id: p.id,
        plate: p.plate ?? 0,
        names: plateStats?.find((s) => s.plate === p.plate)?.names ?? [],
        picture: async (colors: (string | null)[]) => plateThumbnail(await loadPlate(p.id), colors),
      })),
    // The stats come with the files, so the files alone say when to redo it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [plates],
  );
  const sliced = view === "gcode" && plates.length > 0;
  const strip = sliced ? slicedPlates : modelPlates;

  function openSlice(past: SliceJob) {
    setJob(past);
    router.replace(labUrl(slug, kind, fileId, { id: past.id }), { scroll: false });
  }
  function sliceNamed(next: SliceJob) {
    setHistory((all) => all.map((h) => (h.id === next.id ? { ...h, name: next.name } : h)));
    setJob((cur) => (cur?.id === next.id ? { ...cur, name: next.name } : cur));
  }
  function sliceDeleted(id: string) {
    setHistory((all) => all.filter((h) => h.id !== id));
    if (job?.id === id) {
      setJob(null); // back to the part
      router.replace(labUrl(slug, kind, fileId), { scroll: false });
    }
    refreshHistory();
  }
  // The most printed comes first; one that never was is no recommendation.
  const best = history.find((h) => h.prints > 0 && h.files.length > 0) ?? null;

  /** A slice changed by a note: here, and in its place among the others. */
  function noted(next: SliceJob) {
    // The same files, so the preview is not loaded again.
    setJob((cur) => (cur ? { ...next, files: cur.files, plates: cur.plates } : next));
    refreshHistory();
  }

  // The file's filaments, and any more the process prints with: a support
  // interface in another material, say, whatever the file itself uses.
  const settings = useProcessSettings(
    { catalogId, family, machine, process },
    { kind, id: fileId },
    useMemo(
      () => reopened && { family: reopened.family, changes: reopened.presets.process.changes ?? {} },
      [reopened],
    ),
    useMemo(() => (source?.slots ?? []).filter((s) => s.used).map((s) => s.slot), [source]),
  );
  const uses = useMemo(
    () =>
      filamentUses(
        settings.values,
        (presets?.processes.find((p) => p.ref === process)?.facts.uses ?? {}) as Record<string, string[]>,
      ),
    [presets, process, settings.values],
  );
  const slots = useMemo(() => {
    const own = source?.slots ?? [];
    const count = Math.max(own.length, ...Object.keys(uses).map(Number));
    return Array.from({ length: count }, (_, i) => own[i] ?? { slot: i + 1, color: null, type: null, preset: null, used: false });
  }, [source, uses]);
  useEffect(() => {
    if (!presets) return;
    setFilaments((cur) => {
      if (cur.length >= slots.length) return cur;
      const type = (ref: string | null) => presets.filaments.find((f) => f.ref === ref)?.facts.type;
      // A slot added by the process is there for its other material.
      // PLA and PETG hardly stick to each other, so each is the other's.
      const main = type(cur[0] ?? null);
      const others = presets.filaments.filter((f) => f.facts.type !== main);
      const other = others.find((f) => f.facts.type === (main === "PLA" ? "PETG" : "PLA")) ?? others[0];
      return slots.map((s, i) =>
        i < cur.length
          ? cur[i]
          : (presets.project_filaments[String(s.slot)] ?? other?.ref ?? presets.default_filament ?? cur[0] ?? null),
      );
    });
  }, [presets, slots]);
  const chosen = filaments.slice(0, slots.length);
  const ready =
    family && machine && process && settings.ready && slots.length > 0 && chosen.length === slots.length && chosen.every(Boolean);

  /**
   * The spool a slot prints with: the one picked, else the one whose very
   * colour the file asks for. A generated part takes its colours from the
   * inventory, so that is usually the spool it was made for.
   */
  function spoolOf(i: number): Spool | null {
    if (picked[i] !== undefined) return picked[i] === null ? null : (spools[picked[i]] ?? null);
    const color = slots[i]?.color?.slice(0, 7).toUpperCase();
    const material = presets?.filaments.find((f) => f.ref === filaments[i])?.facts.type;
    return (
      (color && spools.find((s) => s.hex === color && (!material || !s.material || sameMaterial(s.material, material)))) ||
      null
    );
  }

  async function slice() {
    if (!ready || !source) return;
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(`${API}/slices`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          file_kind: kind,
          file_id: fileId,
          family,
          machine,
          process,
          filaments: chosen,
          changes: settings.changes,
          spools: slots.map((_, i) => {
            const s = spoolOf(i);
            return s && { filament_id: s.filament_id, color: s.color };
          }),
        }),
      });
      const body = await r.json();
      if (!r.ok) throw new Error(body?.error?.message ?? `HTTP ${r.status}`);
      setJob(body as SliceJob);
      refreshHistory();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Keep the changed settings as what the project's files start with. */
  async function keepChanges(changes: Record<string, string>): Promise<string | null> {
    if (!source) return null;
    try {
      const r = await fetch(`${API}/projects/${source.file.project_id}/slicing/default?family=${family}`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ changes }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => null))?.error?.message ?? `HTTP ${r.status}`);
      return null;
    } catch (e) {
      return (e as Error).message;
    }
  }

  /** Set, or with a null ref clear, a default; ``slot`` for a filament's. */
  async function saveDefault(level: Level, ref: string | null, slot?: number) {
    if (!source) return;
    const offered = slot ? presets?.filaments : presets?.processes;
    const name = offered?.find((p) => p.ref === ref)?.name ?? null;
    const owner = level === "project" ? `projects/${source.file.project_id}` : `catalogs/${catalogId}`;
    const body = !slot ? { process: name } : level === "project" ? { filaments: { [slot]: name } } : { filament: name };
    setError(null);
    try {
      const r = await fetch(`${API}/${owner}/slicing/default?family=${family}`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => null))?.error?.message ?? `HTTP ${r.status}`);
      setPresets((p) => {
        if (!p) return p;
        if (level === "catalog") return { ...p, [slot ? "default_filament" : "default_process"]: ref };
        if (!slot) return { ...p, project_process: ref };
        const { [String(slot)]: _old, ...rest } = p.project_filaments;
        return { ...p, project_filaments: ref ? { ...rest, [slot]: ref } : rest };
      });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (error && !source) {
    return (
      <Alert status="danger">
        <Alert.Content>
          <Alert.Title>{t.openFailed}</Alert.Title>
          <Alert.Description>{error}</Alert.Description>
        </Alert.Content>
      </Alert>
    );
  }
  if (!source) return <Spinner />;

  const projectHref = source.file.project_path === null ? null : projectUrl(slug, source.file.project_path);
  const shownNumber = plates.find((p) => p.id === plate)?.plate;
  const shownStats = job?.plates.find((p) => p.plate === shownNumber);
  const running = job && (job.status === "queued" || job.status === "running");
  const bed = (presets?.machine?.facts.bed as [number, number] | undefined) ?? null;
  const slotColors = slots.map((s, i) => {
    const chosen = presets?.filaments.find((f) => f.ref === filaments[i]);
    // As the server slices it: a slot without a colour gets a stand-in.
    return spoolOf(i)?.hex ?? (chosen?.facts.color as string | undefined) ?? s.color ?? (slots.length > 1 ? toolColor(i) : null);
  });

  return (
    <div className="grid gap-4 lg:grid-cols-[340px_1fr]">
      <div className="flex min-w-0 flex-col gap-4">
        {projectHref && (
          <Link
            href={projectHref}
            title={t.toProject}
            aria-label={`${t.toProject}: ${source.file.project_title}`}
            className="flex w-fit max-w-full items-center gap-1.5 text-sm text-muted hover:text-foreground"
          >
            <LuArrowLeft className="size-4 shrink-0" aria-hidden />
            <span className="truncate">{source.file.project_title}</span>
          </Link>
        )}
        <Card>
          <Card.Header>
            <Card.Title className="truncate">{source.file.name}</Card.Title>
            <Card.Description>
              <Link href={`/${slug}/lab`} className="hover:underline">
                {t.back}
              </Link>
              {" · "}
              {projectHref ? (
                <Link href={projectHref} className="hover:underline">
                  {source.file.project_title}
                </Link>
              ) : (
                source.file.project_title
              )}
              {source.plates > 1 ? ` · ${t.plates.replace("{n}", String(source.plates))}` : ""}
            </Card.Description>
          </Card.Header>
          <Card.Content className="flex flex-col gap-3">
            {best && best.id !== job?.id && (
              <Alert status="success">
                <Alert.Content>
                  <Alert.Title>{t.past.reuse}</Alert.Title>
                  <Alert.Description className="flex flex-col items-start gap-2">
                    <span>{best.name ?? best.presets.process.name}</span>
                    <PrintedBadge prints={best.prints} />
                    <Button size="sm" variant="secondary" onPress={() => openSlice(best)}>
                      {t.past.reuseOpen}
                    </Button>
                  </Alert.Description>
                </Alert.Content>
              </Alert>
            )}
            {families.length === 0 ? (
              <Alert status="warning">
                <Alert.Content>
                  <Alert.Title>{t.noSlicer}</Alert.Title>
                  <Alert.Description>{t.noSlicerHelp}</Alert.Description>
                </Alert.Content>
              </Alert>
            ) : (
              <>
                <Select
                  selectedKey={family}
                  onSelectionChange={(key) => {
                    if (key == null || key === family) return;
                    setFamily(String(key));
                    touched.current.clear();
                    setMachine(null);
                    setProcess(null);
                    setFilaments(source.slots.map(() => null));
                  }}
                  className="flex flex-col gap-1"
                >
                  <Label className="text-xs font-medium text-muted">{t.slicer}</Label>
                  <Select.Trigger>
                    <Select.Value />
                    <Select.Indicator />
                  </Select.Trigger>
                  <Select.Popover>
                    <ListBox>
                      {families.map((f) => (
                        <ListBox.Item key={f.key} id={f.key} textValue={`${f.label} ${f.active?.version}`}>
                          {f.label} {f.active?.version}
                          <ListBox.ItemIndicator />
                        </ListBox.Item>
                      ))}
                    </ListBox>
                  </Select.Popover>
                </Select>
                {source.saved_machine && (
                  <p className="text-xs text-muted">
                    {t.savedWith.replace("{machine}", source.saved_machine)}
                    {source.saved_process ? ` · ${source.saved_process}` : ""}
                  </p>
                )}
                {machines?.length === 0 ? (
                  <Alert status="warning">
                    <Alert.Content>
                      <Alert.Title>{t.noPresets}</Alert.Title>
                      <Alert.Description>
                        {t.noPresetsHelp}{" "}
                        <Link href={`/${slug}/settings#lab-presets`} className="underline">
                          {t.choosePresets}
                        </Link>
                      </Alert.Description>
                    </Alert.Content>
                  </Alert>
                ) : null}
                <PresetPicker label={t.machine} items={machines ?? []} value={machine} onChange={setMachine} />
                <PresetPicker
                  label={t.process}
                  items={presets?.processes ?? []}
                  value={process}
                  onChange={(ref) => {
                    touched.current.add("process");
                    setProcess(ref);
                  }}
                  disabled={!presets}
                />
                {presets && process && (
                  <DefaultFor
                    is={{ project: process === presets.project_process, catalog: process === presets.default_process }}
                    onChange={(level, on) => saveDefault(level, on ? process : null)}
                  />
                )}
                {process && <ProcessSettingsButton state={settings} onKeep={keepChanges} />}
                {slots.map((s, i) => (
                  <div key={s.slot} className="flex flex-col gap-3">
                    <PresetPicker
                      label={[
                        t.filament.replace("{n}", String(s.slot)),
                        ...(uses[String(s.slot)] ?? []).map((u) => t.uses[u] ?? u),
                      ].join(" · ")}
                      color={slotColors[i]}
                      items={presets?.filaments ?? []}
                      value={filaments[i] ?? null}
                      onChange={(ref) => {
                        touched.current.add(`filament-${s.slot}`);
                        setFilaments((cur) => cur.map((f, j) => (j === i ? ref : f)));
                      }}
                      disabled={!presets}
                    />
                    {spools.length > 0 && (
                      <SpoolPicker
                        label={`${t.spool} ${s.slot}`}
                        spools={spools}
                        value={spoolOf(i)}
                        material={presets?.filaments.find((f) => f.ref === filaments[i])?.facts.type}
                        onChange={(n) => setPicked((all) => ({ ...all, [i]: n }))}
                      />
                    )}
                    {presets && filaments[i] && (
                      <DefaultFor
                        is={{
                          project: filaments[i] === presets.project_filaments[String(s.slot)],
                          catalog: filaments[i] === presets.default_filament,
                        }}
                        onChange={(level, on) => saveDefault(level, on ? filaments[i] : null, s.slot)}
                      />
                    )}
                  </div>
                ))}
                <Button variant="primary" onPress={slice} isDisabled={!ready || busy || Boolean(running)}>
                  {running ? <Spinner size="sm" /> : <LuSlice aria-hidden />}
                  {running ? t.slicing : t.slice}
                </Button>
              </>
            )}
            {error && <p className="text-sm text-danger">{error}</p>}
          </Card.Content>
        </Card>
      </div>
      <div className="flex min-w-0 flex-col gap-2">
        {plates.length > 0 && (
          <div className="flex gap-1">
            {(["model", "gcode"] as const).map((v) => (
              <Button key={v} size="sm" variant={view === v ? "primary" : "ghost"} onPress={() => setView(v)}>
                {t.past[v]}
              </Button>
            ))}
          </div>
        )}
        <div className="flex flex-col gap-2 sm:flex-row">
          {strip.length > 1 && (
            <PlateStrip
              plates={strip}
              withStats={sliced && (job?.plates.length ?? 0) > 0}
              slotColors={slotColors}
              selected={(sliced ? plate : modelPlate?.id) ?? ""}
              onSelect={sliced ? setPlate : setModelPlateId}
            />
          )}
          <div className="min-w-0 flex-1">
            {!sliced || !plate ? (
              <ModelViewer
                plate={modelPlate?.model ?? null}
                slotColors={slotColors}
                bed={bed}
                message={modelFailed ? t.past.modelFailed : t.past.modelLoading}
              >
                {running && (
                  <span className="flex items-center gap-2 rounded-lg bg-black/60 px-3 py-2 text-sm text-white">
                    <Spinner size="sm" /> {t.stages[job?.stage ?? "queued"] ?? t.slicing}
                  </span>
                )}
              </ModelViewer>
            ) : plate === ALL_PLATES && job ? (
              <AllPlates job={job} slotColors={slotColors} onOpen={(n) => setPlate(plates.find((p) => p.plate === n)?.id ?? plate)} />
            ) : (
              <GcodeViewer plateId={plate} slotColors={slotColors} bed={bed}>
                {shownStats && <PlateStats stats={shownStats} slotColors={slotColors} />}
              </GcodeViewer>
            )}
          </div>
        </div>
        {/* What came of it, where it is being looked at. */}
        {(job || history.length > 0) && (
          <Card className="mt-2">
            <Card.Header>
              <Card.Title>{t.slices}</Card.Title>
            </Card.Header>
            <Card.Content className="grid items-start gap-4 xl:grid-cols-2">
              {job && (
                <Result
                  job={job}
                  download={download}
                  onNoted={noted}
                  projectHref={projectHref}
                  print={
                    shownNumber != null ? (
                      <SendPrint
                        catalogId={catalogId}
                        slug={slug}
                        sliceId={job.id}
                        plate={shownNumber}
                        name={job.name ?? job.input_name}
                        seconds={shownStats?.seconds ?? null}
                        picture={slicedPlates.find((p) => p.plate === shownNumber)?.picture ?? null}
                      />
                    ) : null
                  }
                />
              )}
              <SliceHistory
                history={history}
                openId={job?.id ?? null}
                onOpen={openSlice}
                onDeleted={sliceDeleted}
                onNamed={sliceNamed}
              />
            </Card.Content>
          </Card>
        )}
      </div>
    </div>
  );
}

function Result({
  job,
  download,
  onNoted,
  projectHref,
  print,
}: {
  job: SliceJob;
  projectHref: string | null;
  /** To send the plate being looked at to a printer. */
  print: ReactNode;
  download: SliceJob["files"][number] | null;
  onNoted: (job: SliceJob) => void;
}) {
  const { dict } = useI18n();
  const t = dict.lab;
  if (job.status === "queued" || job.status === "running") {
    return (
      <Card className={INNER_CARD}>
        <Card.Content className="flex items-center gap-2 text-sm">
          <Spinner size="sm" />
          {t.stages[job.stage ?? "queued"] ?? t.slicing}
        </Card.Content>
      </Card>
    );
  }
  if (job.status === "failed") {
    return (
      <Alert status="danger">
        <Alert.Content>
          <Alert.Title>{t.failed}</Alert.Title>
          <Alert.Description>
            <span className="block">{job.error}</span>
            {job.log_tail && (
              <details className="mt-2">
                <summary className="cursor-pointer text-xs">{t.log}</summary>
                <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap text-xs">{job.log_tail.slice(-3000)}</pre>
              </details>
            )}
          </Alert.Description>
        </Alert.Content>
      </Alert>
    );
  }
  const s = job.summary;
  return (
    <Card className={INNER_CARD}>
      <Card.Header>
        <Card.Title className="flex items-center gap-2 text-sm">
          {t.result}
          {job.cache_hit && (
            <Chip size="sm" variant="soft">
              <LuRefreshCw className="size-3" aria-hidden /> {t.cached}
            </Chip>
          )}
        </Card.Title>
        <Card.Description className="text-xs">
          {job.name && <span className="block font-medium text-foreground">{job.name}</span>}
          {job.presets.process.name} · {job.family} {job.version}
        </Card.Description>
      </Card.Header>
      <Card.Content className="flex flex-col gap-3 text-sm">
        <SliceChanges job={job} />
        <dl className="grid grid-cols-2 gap-x-3 gap-y-1">
          {s?.seconds != null && (
            <>
              <dt className="text-muted">{t.time}</dt>
              <dd className="text-right font-medium tabular-nums">{duration(s.seconds)}</dd>
            </>
          )}
          {s?.grams != null && (
            <>
              <dt className="text-muted">{t.filamentUsed}</dt>
              <dd className="text-right font-medium tabular-nums">{s.grams.toFixed(2)} g</dd>
            </>
          )}
          {job.cost?.filament != null && (
            <>
              <dt className="text-muted">{t.costFilament}</dt>
              <dd className="text-right tabular-nums">
                {job.cost.currency}
                {job.cost.filament}
              </dd>
            </>
          )}
          {job.cost?.machine != null && (
            <>
              <dt className="text-muted">{t.costMachine}</dt>
              <dd className="text-right tabular-nums">
                {job.cost.currency}
                {job.cost.machine}
              </dd>
            </>
          )}
          {job.cost?.total != null && (
            <>
              <dt className="font-medium">{t.costTotal}</dt>
              <dd className="text-right font-semibold tabular-nums">
                {job.cost.currency}
                {job.cost.total}
              </dd>
            </>
          )}
        </dl>
        {job.cost?.note && <p className="text-xs text-muted">{t.costNote}</p>}
        {s && s.filaments.length > 0 && (
          <ul className="flex flex-wrap gap-2 text-xs">
            {s.filaments.map((f) => (
              <li key={f.slot} className="flex items-center gap-1">
                <span
                  className="inline-block size-3 rounded-full border border-separator"
                  style={{ backgroundColor: f.color ?? "transparent" }}
                />
                {f.type ?? `#${f.slot}`} {f.grams != null ? `${f.grams.toFixed(1)} g` : ""}
              </li>
            ))}
          </ul>
        )}
        {download && (
          <a
            href={`/api/slice-files/${download.id}`}
            download={download.name}
            title={download.name}
            className="inline-flex max-w-full items-center gap-2 self-start rounded-lg border border-separator px-3 py-1.5 text-sm hover:border-accent"
          >
            <LuDownload className="size-3.5 shrink-0" aria-hidden />
            <span className="truncate">{download.name}</span>
            <span className="shrink-0 text-xs text-muted">{formatBytes(download.size_bytes)}</span>
          </a>
        )}
        {download && print}
        {download && <SaveSlice key={`save-${job.id}`} job={job} projectHref={projectHref} onChange={onNoted} />}
        {download && <SliceNotes key={job.id} job={job} onChange={onNoted} />}
      </Card.Content>
    </Card>
  );
}

import Link from "next/link";
import { LuDownload, LuFlaskConical, LuUpload } from "react-icons/lu";

import type { Dictionary } from "@/i18n/dictionaries/en";
import type { ProjectFile, SliceSummary } from "@/lib/types";
import { changesUrl, fileUrl, formatBytes } from "@/lib/urls";

import { RemoveFileButton } from "./remove-file-button";

function duration(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min`;
}

/** One line under a `.3mf`: grams, time, and a swatch per filament (FR-087). */
function SliceLine({ slice, dict }: { slice: SliceSummary; dict: Dictionary }) {
  const t = dict.project.slice;
  if (slice.error) return <p className="px-8 text-xs text-muted">{t.unreadable}</p>;
  if (!slice.sliced) return <p className="px-8 text-xs text-muted">{t.notSliced}</p>;
  const facts = [
    slice.grams !== null ? `${Number(slice.grams).toFixed(1)} g` : null,
    slice.seconds !== null ? duration(slice.seconds) : null,
    slice.plates > 1 ? t.plates.replace("{n}", String(slice.plates)) : null,
    slice.supports ? t.supports : null,
  ].filter(Boolean);
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 px-8 text-xs text-muted">
      <span>{facts.join(" · ")}</span>
      {slice.filaments.map((f) => (
        <span key={f.slot} className="flex items-center gap-1" title={f.grams !== null ? `${f.grams.toFixed(1)} g` : undefined}>
          <span
            className="inline-block size-3 rounded-full border border-separator"
            style={{ backgroundColor: f.color ?? "transparent" }}
            aria-hidden
          />
          {f.type ?? `#${f.slot}`}
        </span>
      ))}
    </p>
  );
}

const ORDER = ["print", "mesh", "cad", "script", "electronics", "firmware", "image", "doc", "other"];

/** Files grouped by kind, output files trailing (FR-083). */
const SLICEABLE = /^(?!.*\.gcode\.3mf$).*\.(3mf|stl)$/i;

export function FileList({
  files,
  dict,
  slug,
  originId,
  readOnly = false,
}: {
  files: ProjectFile[];
  dict: Dictionary;
  slug?: string;
  /** The project itself, to link each file's last change. */
  originId?: string;
  /** An earlier change: nothing is removed from it. */
  readOnly?: boolean;
}) {
  const t = dict.project;
  const groups: { label: string; files: ProjectFile[] }[] = [];
  for (const kind of ORDER) {
    const list = files.filter((f) => !f.is_output && f.kind === kind);
    if (list.length) groups.push({ label: t.kinds[kind] ?? kind, files: list });
  }
  const output = files.filter((f) => f.is_output);
  if (output.length) groups.push({ label: t.output, files: output });

  // Columns line up over every group: each as wide as its widest value, and
  // a button that some rows have leaves its place in the others.
  const widest = (texts: string[]) => ({ minWidth: `${Math.max(0, ...texts.map((x) => x.length)) + 0.25}ch` });
  const sizeWidth = widest(files.map((f) => formatBytes(f.size_bytes)));
  const changeWidth = widest(files.map((f) => (f.change === null ? "" : `#${f.change}`)));
  const inLab = (f: ProjectFile) => !!slug && SLICEABLE.test(f.rel_path);
  const removable = (f: ProjectFile) => !readOnly && f.origin === "upload";
  const anyInLab = files.some(inLab);
  const anyRemovable = files.some(removable);
  const place = <span className="w-7 shrink-0" aria-hidden />;

  return (
    <div className="flex flex-col gap-4">
      {groups.map((group) => (
        <section key={group.label} className="flex flex-col gap-1">
          <h3 className="text-xs font-medium uppercase tracking-wide text-muted">
            {group.label}
          </h3>
          <ul className="flex flex-col">
            {group.files.map((f) => (
              <li key={f.id} className="flex flex-col">
                <div className="flex items-center gap-1">
                <a
                  href={fileUrl(f.id, { download: true })}
                  className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-default"
                  title={t.download}
                >
                  <LuDownload className="size-4 shrink-0 text-muted" aria-hidden />
                  <span className="min-w-0 flex-1 truncate">{f.rel_path}</span>
                  {f.origin === "upload" && f.change === null && (
                    <LuUpload className="size-3.5 shrink-0 text-muted" aria-label={t.uploaded}>
                      <title>{t.uploaded}</title>
                    </LuUpload>
                  )}
                </a>
                {slug && originId && f.change !== null && (
                  <Link
                    href={changesUrl(slug, originId, f.change)}
                    className="box-content shrink-0 rounded-md px-1 py-1.5 text-right text-xs tabular-nums text-muted hover:bg-default hover:text-foreground"
                    style={changeWidth}
                    title={dict.changes.lastTouched.replace("{n}", String(f.change))}
                    aria-label={`${f.rel_path}: ${dict.changes.lastTouched.replace("{n}", String(f.change))}`}
                  >
                    #{f.change}
                  </Link>
                )}
                <span
                  className="box-content shrink-0 whitespace-nowrap px-1 text-right text-xs tabular-nums text-muted"
                  style={sizeWidth}
                >
                  {formatBytes(f.size_bytes)}
                </span>
                {inLab(f) ? (
                  <Link
                    href={`/${slug}/lab?kind=project&file=${f.id}`}
                    className="rounded-md p-1.5 text-muted hover:bg-default hover:text-foreground"
                    title={dict.lab.openInLab}
                    aria-label={dict.lab.openInLab}
                  >
                    <LuFlaskConical className="size-4" aria-hidden />
                  </Link>
                ) : (
                  anyInLab && place
                )}
                {removable(f) ? <RemoveFileButton fileId={f.id} name={f.rel_path} /> : anyRemovable && place}
                </div>
                {f.slice && <SliceLine slice={f.slice} dict={dict} />}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

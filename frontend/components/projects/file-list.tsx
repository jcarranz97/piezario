import { LuDownload } from "react-icons/lu";

import type { Dictionary } from "@/i18n/dictionaries/en";
import type { ProjectFile } from "@/lib/types";
import { fileUrl, formatBytes } from "@/lib/urls";

const ORDER = ["print", "mesh", "cad", "script", "electronics", "firmware", "image", "doc", "other"];

/** Files grouped by kind, output files trailing (FR-083). */
export function FileList({ files, dict }: { files: ProjectFile[]; dict: Dictionary }) {
  const t = dict.project;
  const groups: { label: string; files: ProjectFile[] }[] = [];
  for (const kind of ORDER) {
    const list = files.filter((f) => !f.is_output && f.kind === kind);
    if (list.length) groups.push({ label: t.kinds[kind] ?? kind, files: list });
  }
  const output = files.filter((f) => f.is_output);
  if (output.length) groups.push({ label: t.output, files: output });

  return (
    <div className="flex flex-col gap-4">
      {groups.map((group) => (
        <section key={group.label} className="flex flex-col gap-1">
          <h3 className="text-xs font-medium uppercase tracking-wide text-muted">
            {group.label}
          </h3>
          <ul className="flex flex-col">
            {group.files.map((f) => (
              <li key={f.id}>
                <a
                  href={fileUrl(f.id, { download: true })}
                  className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-default"
                  title={t.download}
                >
                  <LuDownload className="size-4 shrink-0 text-muted" aria-hidden />
                  <span className="min-w-0 flex-1 truncate">{f.rel_path}</span>
                  <span className="shrink-0 text-xs text-muted">{formatBytes(f.size_bytes)}</span>
                </a>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

import { Chip } from "@heroui/react";
import { LuArchive, LuFileMinus, LuFilePen, LuFilePlus, LuFlaskConical, LuPin, LuRocket, LuTerminal } from "react-icons/lu";

import type { Dictionary } from "@/i18n/dictionaries/en";
import type { Change, Differences } from "@/lib/types";

/** A change in words: its description, or what made it. */
export function changeTitle(v: Change, dict: Dictionary): string {
  const t = dict.changes;
  const made = t.events[v.event]?.replace("{n}", String(v.restored_from ?? ""));
  return v.message.split("\n")[0] || made || v.event;
}

/** Where it came from, its marks. */
export function ChangeMarks({
  change: v,
  released,
  latest,
  dict,
}: {
  change: Change;
  /** The release everybody uses. */
  released: number | null;
  latest: boolean;
  dict: Dictionary;
}) {
  const t = dict.changes;
  return (
    <>
      {v.releases.map((r) => (
        <Chip key={r} size="sm" color={r === released ? "success" : "default"} variant="soft">
          <LuRocket className="size-3" aria-hidden /> v{r}
          {r === released ? ` · ${t.released}` : ""}
        </Chip>
      ))}
      {latest && v.releases.length === 0 && (
        <Chip size="sm" color="warning" variant="soft">
          <LuFlaskConical className="size-3" aria-hidden /> {t.latest}
        </Chip>
      )}
      {v.channel === "cli" && (
        <Chip size="sm" variant="soft">
          <LuTerminal className="size-3" aria-hidden /> {t.fromTerminal}
        </Chip>
      )}
      {v.kept && (
        <Chip size="sm" variant="soft" color="accent">
          <LuPin className="size-3" aria-hidden /> {t.kept}
        </Chip>
      )}
      {v.purged_at && (
        <Chip size="sm" variant="soft" color="warning">
          <LuArchive className="size-3" aria-hidden /> {t.purged}
        </Chip>
      )}
    </>
  );
}

const SHOWN = 6;

/** The files a change added, changed, renamed and removed. */
export function ChangedFiles({ differences: changes, dict }: { differences: Differences; dict: Dictionary }) {
  const t = dict.changes;
  const renamed = new Set(changes.renamed.map((r) => r.to_path));
  const rows = [
    ...changes.added.map((p) => ({ icon: LuFilePlus, tone: "text-success", label: t.added, text: p })),
    ...changes.changed
      .filter((p) => !renamed.has(p))
      .map((p) => ({ icon: LuFilePen, tone: "text-accent", label: t.changed, text: p })),
    ...changes.renamed.map((r) => ({
      icon: LuFilePen,
      tone: "text-accent",
      label: changes.changed.includes(r.to_path) ? `${t.renamed}, ${t.changed}` : t.renamed,
      text: `${r.from_path} → ${r.to_path}`,
    })),
    ...changes.removed.map((p) => ({ icon: LuFileMinus, tone: "text-danger", label: t.removed, text: p })),
  ];
  if (rows.length === 0) return <p className="text-xs text-muted">{t.noFiles}</p>;
  return (
    <ul className="flex flex-col gap-0.5 text-xs">
      {rows.slice(0, SHOWN).map((r) => (
        <li key={`${r.label}:${r.text}`} className="flex min-w-0 items-center gap-1.5">
          <r.icon className={`size-3.5 shrink-0 ${r.tone}`} aria-hidden />
          <span className="sr-only">{r.label}</span>
          <span className="truncate" title={`${r.label}: ${r.text}`}>
            {r.text}
          </span>
        </li>
      ))}
      {rows.length > SHOWN && <li className="text-muted">{t.more.replace("{n}", String(rows.length - SHOWN))}</li>}
    </ul>
  );
}

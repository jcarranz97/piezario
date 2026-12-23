"use client";

import { Button, Popover } from "@heroui/react";
import Link from "next/link";
import { useState } from "react";
import { LuCheck, LuChevronDown, LuFlaskConical, LuRocket } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import type { Change, ProjectDetail, Release } from "@/lib/types";
import { changesUrl, projectUrl } from "@/lib/urls";

import { changeTitle } from "./change-summary";

/** Which release or change of the project the page shows, and any other. */
export function ChangePicker({
  slug,
  project: p,
  changes,
  releases,
}: {
  slug: string;
  project: ProjectDetail;
  changes: Change[];
  releases: Release[];
}) {
  const { dict } = useI18n();
  const t = dict.changes;
  const [open, setOpen] = useState(false);
  const isReleased = p.change === p.released_change;
  const words = new Map(changes.map((c) => [c.number, changeTitle(c, dict)]));
  const latest = releases[0];
  const was = releases.find((r) => r.change === p.change);
  // What nobody has yet, and then every release.
  const trying = changes.filter((c) => c.number > (p.released_change ?? 0));

  const row = (key: string, href: string, on: boolean, name: string, note: string, isRelease: boolean) => (
    <li key={key}>
      <Link
        href={href}
        onClick={() => setOpen(false)}
        aria-current={on || undefined}
        className={`flex items-start gap-2 rounded-lg px-2 py-2 text-sm hover:bg-default ${on ? "bg-default" : ""}`}
      >
        {isRelease ? (
          <LuRocket className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
        ) : (
          <LuFlaskConical className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
        )}
        <span className="min-w-0 flex-1">
          <span className="font-medium">{name}</span>
          {note && <span className="block truncate text-xs text-muted">{note}</span>}
        </span>
        {on && <LuCheck className="mt-0.5 size-4 shrink-0" aria-hidden />}
      </Link>
    </li>
  );

  return (
    <Popover isOpen={open} onOpenChange={setOpen}>
      <Button size="sm" variant="secondary" aria-label={t.pick}>
        {isReleased ? (
          <LuRocket className="size-3.5 text-success" aria-hidden />
        ) : (
          <LuFlaskConical className="size-3.5 text-warning" aria-hidden />
        )}
        {isReleased
          ? `v${p.release} · ${t.released}`
          : was
            ? `v${was.number} · ${t.earlier}`
            : `#${p.change} · ${t.unreleased}`}
        <LuChevronDown className="size-3.5" aria-hidden />
      </Button>
      <Popover.Content className="w-80 max-w-[calc(100vw-2rem)]" placement="bottom start">
        <Popover.Dialog className="flex max-h-[60vh] flex-col gap-3 overflow-y-auto p-2">
          {trying.length > 0 && (
            <section>
              <h3 className="px-2 pb-1 text-xs font-medium text-muted">{t.trying}</h3>
              <ul>
                {trying.map((c) =>
                  row(
                    `c${c.number}`,
                    projectUrl(slug, p.path, c.number),
                    p.change === c.number,
                    `#${c.number}${c.number === p.head ? ` · ${t.latest}` : ""}`,
                    words.get(c.number) ?? "",
                    false,
                  ),
                )}
              </ul>
            </section>
          )}
          {releases.length > 0 && (
            <section>
              <h3 className="px-2 pb-1 text-xs font-medium text-muted">{t.releases}</h3>
              <ul>
                {releases.map((r) =>
                  row(
                    `r${r.number}`,
                    r.number === latest.number
                      ? projectUrl(slug, p.path)
                      : `${projectUrl(slug, p.path)}?release=${r.number}`,
                    p.change === r.change && (r.number === latest.number || r.change !== latest.change),
                    `v${r.number} · #${r.change}`,
                    r.notes.split("\n")[0] || (words.get(r.change) ?? ""),
                    true,
                  ),
                )}
              </ul>
            </section>
          )}
          <Link href={changesUrl(slug, p.origin_id)} className="px-2 pb-1 text-sm underline" onClick={() => setOpen(false)}>
            {t.seeAll}
          </Link>
        </Popover.Dialog>
      </Popover.Content>
    </Popover>
  );
}

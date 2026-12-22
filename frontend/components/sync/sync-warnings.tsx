"use client";

import { fill } from "@/i18n/format";
import { useI18n } from "@/i18n/provider";
import type { SyncWarning } from "@/lib/types";

const SHOWN = 20;

/** What a sync, or the copy of a repository, wants somebody to know. */
export function SyncWarnings({ warnings }: { warnings: SyncWarning[] }) {
  const { dict } = useI18n();
  const t = dict.sync;
  if (warnings.length === 0) return null;
  return (
    <div>
      <p className="font-medium">{t.warnings}</p>
      <ul className="list-disc pl-5 text-muted">
        {warnings.slice(0, SHOWN).map((w, i) => (
          <li key={i}>
            {t.warningCodes[w.code]
              ? fill(
                  t.warningCodes[w.code],
                  Object.fromEntries(Object.entries(w.details).map(([k, v]) => [k, String(v)])),
                )
              : w.message}
          </li>
        ))}
        {warnings.length > SHOWN && (
          <li>{fill(t.moreChanges, { count: String(warnings.length - SHOWN) })}</li>
        )}
      </ul>
    </div>
  );
}

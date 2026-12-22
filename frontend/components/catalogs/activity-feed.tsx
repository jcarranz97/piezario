import { fill } from "@/i18n/format";
import { getServerI18n } from "@/i18n/server";
import { formatDateTime } from "@/lib/format";
import type { AuditEntry } from "@/lib/types";

export async function ActivityFeed({ entries }: { entries: AuditEntry[] }) {
  const { dict, locale, timeZone } = await getServerI18n();
  const t = dict.catalog;
  if (entries.length === 0) {
    return <p className="text-sm text-muted">{t.activityEmpty}</p>;
  }
  return (
    <ul className="flex flex-col gap-2">
      {entries.map((e) => {
        const role = e.details.role ?? e.details.to;
        const template = t.actions[e.action] ?? e.action;
        const text = fill(template, {
          username: String(e.details.username ?? ""),
          commit: String(e.details.commit_sha ?? "").slice(0, 7),
          repo: String(e.details.repo ?? ""),
          path: String(e.details.path ?? ""),
          file: String(e.details.file ?? ""),
          printer: String(e.details.printer ?? e.details.name ?? ""),
          to: String(e.details.to ?? ""),
          removed: String(e.details.removed ?? ""),
          role:
            role === "owner" || role === "editor"
              ? dict.catalogs.roles[role].toLowerCase()
              : String(role ?? ""),
        });
        return (
          <li key={e.id} className="flex flex-wrap items-baseline gap-x-2 text-sm">
            <span className="font-medium">{e.actor ?? dict.catalog.via.system}</span>
            <span>{text}</span>
            <span className="text-xs text-muted">
              {formatDateTime(e.created_at, { locale, timeZone })}
              {e.channel !== "web" && ` · ${t.via[e.channel]}`}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

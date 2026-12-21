import { Card } from "@heroui/react";

import { getServerI18n } from "@/i18n/server";
import { getBackendStatus } from "@/lib/system.api";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const [{ dict }, status] = await Promise.all([
    getServerI18n(),
    getBackendStatus(),
  ]);
  const t = dict.status;

  const rows: [string, string][] = status.reachable
    ? [
        [t.backend, t.ok],
        [t.database, status.health.database === "ok" ? t.ok : t.down],
        [t.version, `${status.version.version} (${status.version.git_sha})`],
      ]
    : [[t.backend, t.down]];

  return (
    <div className="space-y-8">
      <section>
        <h1 className="text-3xl font-semibold">{dict.app.name}</h1>
        <p className="mt-2 text-neutral-600">{dict.app.tagline}</p>
      </section>

      <Card className="max-w-md">
        <Card.Header>
          <Card.Title>{t.heading}</Card.Title>
        </Card.Header>
        <Card.Content>
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
            {rows.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-neutral-500">{label}</dt>
                <dd className="font-medium">{value}</dd>
              </div>
            ))}
          </dl>
        </Card.Content>
      </Card>
    </div>
  );
}

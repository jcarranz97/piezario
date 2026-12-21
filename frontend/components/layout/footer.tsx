import { getServerI18n } from "@/i18n/server";
import { getBackendStatus } from "@/lib/system.api";

/** Which build is running, and whether the API answers. */
export async function Footer() {
  const [{ dict }, status] = await Promise.all([
    getServerI18n(),
    getBackendStatus(),
  ]);
  const text = status.reachable
    ? `${dict.app.name} ${status.version.version} · ${status.version.git_sha}`
    : `${dict.status.backend}: ${dict.status.down}`;
  return (
    <footer className="mx-auto max-w-6xl px-6 pb-8 pt-4 text-xs text-muted">
      {text}
    </footer>
  );
}

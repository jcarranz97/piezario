/**
 * URL builders. Paths contain spaces and `+` (FR-094), so each segment is
 * encoded on its own; never build these by hand.
 */

export function projectUrl(slug: string, path: string): string {
  return `/${slug}/projects/${path.split("/").map(encodeURIComponent).join("/")}`;
}

/** A file through the frontend's own route, which adds the session. */
export function fileUrl(fileId: string, opts: { download?: boolean } = {}): string {
  return `/api/files/${fileId}${opts.download ? "?download=1" : ""}`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`;
}

/** A font or icon, inline; the hash makes a changed file a new URL. */
export function assetUrl(asset: { id: string; content_hash: string }, download = false): string {
  const query = new URLSearchParams();
  if (asset.content_hash) query.set("v", asset.content_hash.slice(0, 16));
  if (download) query.set("download", "1");
  const qs = query.toString();
  return qs ? `/api/assets/${asset.id}?${qs}` : `/api/assets/${asset.id}`;
}

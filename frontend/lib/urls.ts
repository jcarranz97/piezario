/**
 * URL builders. Paths contain spaces and `+` (FR-094), so each segment is
 * encoded on its own; never build these by hand.
 */

/** A project's page: what everybody uses, or one of its changes. */
export function projectUrl(slug: string, path: string, change?: number | null): string {
  return `/${slug}/projects/${path.split("/").map(encodeURIComponent).join("/")}${change ? `?change=${change}` : ""}`;
}

/** A project's history, or one change of it. */
export function changesUrl(slug: string, projectId: string, number?: number): string {
  return `/${slug}/changes/${projectId}${number ? `/${number}` : ""}`;
}

/** A file in the Lab, on one of its slices if given. */
export function labUrl(slug: string, kind: string, fileId: string, slice?: { id: string; plate?: number }): string {
  const at = slice ? `&slice=${slice.id}${slice.plate ? `&plate=${slice.plate}` : ""}` : "";
  return `/${slug}/lab?kind=${kind}&file=${fileId}${at}`;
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

/** A supply's photo; the hash makes a replaced photo a new URL. */
export function supplyPhotoUrl(catalogId: string, supply: { key: string; photo_hash: string | null }): string {
  const v = supply.photo_hash ? `?v=${supply.photo_hash.slice(0, 16)}` : "";
  return `/api/catalogs/${catalogId}/supplies/${encodeURIComponent(supply.key)}/photo${v}`;
}

export function supplyUrl(slug: string, key: string): string {
  return `/${slug}/supplies/${encodeURIComponent(key)}`;
}

/** A UUID's shape, for ids taken from a query string. */
export function isUuidLike(value: string): boolean {
  return /^[0-9a-f-]{36}$/i.test(value);
}

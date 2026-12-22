import type { Toolpath } from "./gcode";

/**
 * The plates' toolpaths, read once and shared by the viewer and the
 * thumbnails. A slice file never changes, so its id is the key; the
 * least recently used go first, since a large plate is tens of MB.
 */
const KEEP = 8;
const cache = new Map<string, Promise<Toolpath>>();
const waiting = new Map<number, { resolve: (p: Toolpath) => void; reject: (e: Error) => void }>();
let worker: Worker | null = null;
let next = 0;

function getWorker(): Worker {
  if (worker) return worker;
  worker = new Worker(new URL("./gcode.worker.ts", import.meta.url), { type: "module" });
  worker.onmessage = (event: MessageEvent<{ id: number; path?: Toolpath; error?: string }>) => {
    const { id, path, error } = event.data;
    const w = waiting.get(id);
    waiting.delete(id);
    if (path) w?.resolve(path);
    else w?.reject(new Error(error));
  };
  worker.onerror = () => {
    for (const w of waiting.values()) w.reject(new Error("worker"));
    waiting.clear();
    worker = null;
  };
  return worker;
}

export function loadPlate(fileId: string): Promise<Toolpath> {
  const known = cache.get(fileId);
  if (known) {
    cache.delete(fileId);
    cache.set(fileId, known);
    return known;
  }
  const path = new Promise<Toolpath>((resolve, reject) => {
    const id = next++;
    waiting.set(id, { resolve, reject });
    getWorker().postMessage({ id, url: new URL(`/api/slice-files/${fileId}`, window.location.origin).href });
  });
  cache.set(fileId, path);
  path.catch(() => cache.delete(fileId));
  while (cache.size > KEEP) cache.delete(cache.keys().next().value as string);
  return path;
}

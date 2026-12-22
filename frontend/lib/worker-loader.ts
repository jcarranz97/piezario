/**
 * Loads by key through a worker, once: what was read is kept and shared,
 * and the least recently used go first, since each can be tens of MB.
 * The worker answers `{ id, result }` or `{ id, error }`.
 */
export function workerLoader<Request extends object, Result>(create: () => Worker, keep: number) {
  const cache = new Map<string, Promise<Result>>();
  const waiting = new Map<number, { resolve: (r: Result) => void; reject: (e: Error) => void }>();
  let worker: Worker | null = null;
  let next = 0;

  function getWorker(): Worker {
    if (worker) return worker;
    worker = create();
    worker.onmessage = (event: MessageEvent<{ id: number; result?: Result; error?: string }>) => {
      const { id, result, error } = event.data;
      const w = waiting.get(id);
      waiting.delete(id);
      if (result) w?.resolve(result);
      else w?.reject(new Error(error));
    };
    worker.onerror = () => {
      for (const w of waiting.values()) w.reject(new Error("worker"));
      waiting.clear();
      worker = null;
    };
    return worker;
  }

  return (key: string, request: Request): Promise<Result> => {
    const known = cache.get(key);
    if (known) {
      cache.delete(key);
      cache.set(key, known);
      return known;
    }
    const loading = new Promise<Result>((resolve, reject) => {
      const id = next++;
      waiting.set(id, { resolve, reject });
      getWorker().postMessage({ id, ...request });
    });
    cache.set(key, loading);
    loading.catch(() => cache.delete(key));
    while (cache.size > keep) cache.delete(cache.keys().next().value as string);
    return loading;
  };
}

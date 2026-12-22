import { parseStl, parseThreeMf } from "./model-file";

/** Fetches and reads a 3MF or STL off the main thread. */
self.onmessage = async (event: MessageEvent<{ id: number; url: string; stl: boolean }>) => {
  const { id, url, stl } = event.data;
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error(String(r.status));
    const buffer = await r.arrayBuffer();
    const result = stl ? parseStl(buffer) : parseThreeMf(buffer);
    self.postMessage({ id, result }, {
      transfer: result.flatMap((p) => p.meshes.flatMap((m) => [m.positions.buffer, m.indices.buffer])),
    });
  } catch (e) {
    self.postMessage({ id, error: String(e) });
  }
};

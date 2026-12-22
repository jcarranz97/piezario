import { parseGcode } from "./gcode";

/** Fetches and reads a plate off the main thread: it can be tens of MB. */
self.onmessage = async (event: MessageEvent<{ id: number; url: string }>) => {
  const { id, url } = event.data;
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error(String(r.status));
    const p = parseGcode(await r.text());
    // Copies of the used length: the parser's own buffers have room to grow.
    const path = {
      ...p,
      ends: p.ends.slice(),
      width: p.width.slice(),
      height: p.height.slice(),
      feature: p.feature.slice(),
      tool: p.tool.slice(),
    };
    self.postMessage({ id, result: path }, {
      transfer: [path.ends, path.width, path.height, path.feature, path.tool].map((a) => a.buffer),
    });
  } catch (e) {
    self.postMessage({ id, error: String(e) });
  }
};

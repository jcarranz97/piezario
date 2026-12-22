import { parseGcode, type Segments } from "./gcode";

const buffers = (s: Segments) => [s.ends, s.width, s.height, s.feature, s.tool, s.speed].map((a) => a.buffer);

/** Fetches and reads a plate off the main thread: it can be tens of MB. */
self.onmessage = async (event: MessageEvent<{ id: number; url: string }>) => {
  const { id, url } = event.data;
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error(String(r.status));
    const path = parseGcode(await r.text());
    self.postMessage({ id, result: path }, {
      transfer: [
        ...buffers(path),
        ...(path.shell ? buffers(path.shell) : []),
        ...[path.travel, path.retractions, path.toolChanges].flatMap((m) => [m.points.buffer, m.at.buffer]),
      ],
    });
  } catch (e) {
    self.postMessage({ id, error: String(e) });
  }
};

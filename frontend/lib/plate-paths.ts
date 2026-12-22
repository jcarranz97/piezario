import type { Toolpath } from "./gcode";
import type { ModelPlate } from "./model-file";
import { workerLoader } from "./worker-loader";

const absolute = (path: string) => new URL(path, window.location.origin).href;

const toolpaths = workerLoader<{ url: string }, Toolpath>(
  () => new Worker(new URL("./gcode.worker.ts", import.meta.url), { type: "module" }),
  8,
);

/** A plate's toolpath, shared by the viewer and the thumbnails. */
export function loadPlate(fileId: string): Promise<Toolpath> {
  return toolpaths(fileId, { url: absolute(`/api/slice-files/${fileId}`) });
}

const models = workerLoader<{ url: string; stl: boolean }, ModelPlate[]>(
  () => new Worker(new URL("./model.worker.ts", import.meta.url), { type: "module" }),
  2,
);

/** The part itself, by plate, as the file being sliced holds it. */
export function loadModel(kind: "project" | "run", fileId: string, name: string): Promise<ModelPlate[]> {
  const path = kind === "run" ? `/api/customizer-files/${fileId}` : `/api/files/${fileId}`;
  return models(`${kind}:${fileId}`, { url: absolute(path), stl: /\.stl$/i.test(name) });
}

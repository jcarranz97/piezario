/**
 * A G-code reader for the Lab's preview (FR-305).
 *
 * Written here rather than taken from a viewer library: the ones that look
 * like a slicer's own preview are GPL, which Piezario keeps out (NFR-029),
 * and the MIT ones draw thin lines. What it needs to understand is small:
 * absolute or relative moves, arcs, the layer and feature comments Orca,
 * Snapmaker Orca and Bambu Studio all write, and tool changes. Everything
 * else in the file is skipped.
 *
 * The result is flat typed arrays, one entry per extruded segment, in file
 * order, so a layer is a contiguous range and the renderer shows "up to
 * layer n" by drawing a prefix.
 */

export type Feature = { name: string; color: string };

/** The slicers' own palette, so a preview reads the way the desktop one does. */
export const FEATURES: Feature[] = [
  { name: "Outer wall", color: "#FF7D38" },
  { name: "Inner wall", color: "#FFE64D" },
  { name: "Overhang wall", color: "#1F1FFF" },
  { name: "Sparse infill", color: "#B03029" },
  { name: "Internal solid infill", color: "#9654CC" },
  { name: "Top surface", color: "#F04040" },
  { name: "Bottom surface", color: "#6666C7" },
  { name: "Ironing", color: "#FF8C69" },
  { name: "Bridge", color: "#4D80BA" },
  { name: "Gap infill", color: "#FFFFFF" },
  { name: "Skirt", color: "#00876E" },
  { name: "Brim", color: "#00876E" },
  { name: "Support", color: "#00FF00" },
  { name: "Support interface", color: "#008000" },
  { name: "Support transition", color: "#008000" },
  { name: "Prime tower", color: "#B3E3AB" },
  { name: "Custom", color: "#5ED194" },
  { name: "Other", color: "#BBBBBB" },
];

const FEATURE_INDEX = new Map(FEATURES.map((f, i) => [f.name.toLowerCase(), i]));
const ALIASES: Record<string, string> = {
  perimeter: "inner wall",
  "external perimeter": "outer wall",
  "overhang perimeter": "overhang wall",
  "internal infill": "sparse infill",
  "solid infill": "internal solid infill",
  "top solid infill": "top surface",
  "bottom solid infill": "bottom surface",
  "bridge infill": "bridge",
  "internal bridge": "bridge",
  "support material": "support",
  "support material interface": "support interface",
  "wipe tower": "prime tower",
  "floating vertical shell": "internal solid infill",
};
const OTHER = FEATURES.length - 1;

function featureOf(name: string): number {
  const key = name.trim().toLowerCase();
  return FEATURE_INDEX.get(key) ?? FEATURE_INDEX.get(ALIASES[key] ?? "") ?? OTHER;
}

export type Toolpath = {
  count: number;
  /** x0 y0 z0 x1 y1 z1 per segment. */
  ends: Float32Array;
  /** Extrusion width and layer height per segment, in mm. */
  width: Float32Array;
  height: Float32Array;
  feature: Uint8Array;
  tool: Uint8Array;
  /** Index of the first segment of each layer, plus a final total. */
  layerStart: number[];
  layerZ: number[];
  /** Which features and tools occur, for the legend. */
  features: number[];
  tools: number[];
  bounds: { min: [number, number, number]; max: [number, number, number] };
  /** From the header, when the slicer wrote one. */
  estimatedSeconds: number | null;
};

class Grow {
  ends = new Float32Array(6 * 4096);
  width = new Float32Array(4096);
  height = new Float32Array(4096);
  feature = new Uint8Array(4096);
  tool = new Uint8Array(4096);
  n = 0;

  push(x0: number, y0: number, z0: number, x1: number, y1: number, z1: number, w: number, h: number, f: number, t: number) {
    if (this.n === this.width.length) this.grow();
    const i = this.n++;
    const o = i * 6;
    this.ends[o] = x0;
    this.ends[o + 1] = y0;
    this.ends[o + 2] = z0;
    this.ends[o + 3] = x1;
    this.ends[o + 4] = y1;
    this.ends[o + 5] = z1;
    this.width[i] = w;
    this.height[i] = h;
    this.feature[i] = f;
    this.tool[i] = t;
  }

  private grow() {
    const size = this.width.length * 2;
    const e = new Float32Array(size * 6);
    e.set(this.ends);
    this.ends = e;
    for (const key of ["width", "height"] as const) {
      const a = new Float32Array(size);
      a.set(this[key]);
      this[key] = a;
    }
    for (const key of ["feature", "tool"] as const) {
      const a = new Uint8Array(size);
      a.set(this[key]);
      this[key] = a;
    }
  }
}

function param(words: string[], letter: string): number | null {
  for (const w of words) {
    if (w.charCodeAt(0) === letter.charCodeAt(0)) {
      const v = Number(w.slice(1));
      return Number.isFinite(v) ? v : null;
    }
  }
  return null;
}

const ARC_STEP_MM = 0.5;

/** Read a plate's G-code. */
export function parseGcode(text: string): Toolpath {
  const out = new Grow();
  let x = 0;
  let y = 0;
  let z = 0;
  let e = 0;
  let absolute = true;
  let absoluteE = true;
  let width = 0.45;
  let height = 0.2;
  let feature = OTHER;
  let tool = 0;
  let layerZ = 0;
  const layerStart: number[] = [];
  const layerZs: number[] = [];
  const featureSeen = new Set<number>();
  const toolSeen = new Set<number>();
  let estimatedSeconds: number | null = null;
  const min: [number, number, number] = [Infinity, Infinity, Infinity];
  const max: [number, number, number] = [-Infinity, -Infinity, -Infinity];
  let pendingLayer = false;

  function startLayerIfDue(zNow: number) {
    if (!pendingLayer && layerStart.length) return;
    pendingLayer = false;
    // The purge line before the first layer change prints at that height.
    if (layerZs.length && Math.abs(layerZs[layerZs.length - 1] - zNow) < 1e-4) return;
    if (layerStart.length && layerStart[layerStart.length - 1] === out.n) {
      layerZs[layerZs.length - 1] = zNow;
      return;
    }
    layerStart.push(out.n);
    layerZs.push(zNow);
  }

  function extrude(nx: number, ny: number, nz: number) {
    startLayerIfDue(layerZ || nz);
    out.push(x, y, z, nx, ny, nz, width, height, feature, tool);
    featureSeen.add(feature);
    toolSeen.add(tool);
    if (nx < min[0]) min[0] = nx;
    if (ny < min[1]) min[1] = ny;
    if (nz < min[2]) min[2] = nz;
    if (nx > max[0]) max[0] = nx;
    if (ny > max[1]) max[1] = ny;
    if (nz > max[2]) max[2] = nz;
  }

  const lines = text.split("\n");
  for (let li = 0; li < lines.length; li++) {
    let line = lines[li];
    const c0 = line.charCodeAt(0);
    if (c0 === 59 /* ; */) {
      if (line.startsWith(";TYPE:")) feature = featureOf(line.slice(6));
      else if (line.startsWith(";WIDTH:")) width = Number(line.slice(7)) || width;
      else if (line.startsWith(";HEIGHT:")) height = Number(line.slice(8)) || height;
      else if (line.startsWith(";Z:")) layerZ = Number(line.slice(3)) || layerZ;
      else if (line.startsWith(";LAYER_CHANGE") || line.startsWith("; CHANGE_LAYER")) pendingLayer = true;
      else if (line.startsWith("; FEATURE: ")) feature = featureOf(line.slice(11));
      else if (line.startsWith("; LINE_WIDTH: ")) width = Number(line.slice(14)) || width;
      else if (line.startsWith("; LAYER_HEIGHT: ")) height = Number(line.slice(16)) || height;
      else if (line.startsWith("; Z_HEIGHT: ")) layerZ = Number(line.slice(12)) || layerZ;
      else if (estimatedSeconds === null && line.includes("estimated printing time")) {
        const m = line.match(/(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)m\s*)?(?:(\d+)s)/);
        if (m) estimatedSeconds = (+(m[1] ?? 0) * 24 + +(m[2] ?? 0)) * 3600 + +(m[3] ?? 0) * 60 + +(m[4] ?? 0);
      }
      continue;
    }
    const semi = line.indexOf(";");
    if (semi >= 0) line = line.slice(0, semi);
    line = line.trim();
    if (!line) continue;
    const words = line.split(/\s+/);
    const cmd = words[0].toUpperCase();
    if (cmd === "G0" || cmd === "G1") {
      const px = param(words, "X");
      const py = param(words, "Y");
      const pz = param(words, "Z");
      const pe = param(words, "E");
      const nx = px === null ? x : absolute ? px : x + px;
      const ny = py === null ? y : absolute ? py : y + py;
      const nz = pz === null ? z : absolute ? pz : z + pz;
      let de = 0;
      if (pe !== null) {
        de = absoluteE ? pe - e : pe;
        e = absoluteE ? pe : e + pe;
      }
      if (de > 0 && (nx !== x || ny !== y)) extrude(nx, ny, nz);
      x = nx;
      y = ny;
      z = nz;
    } else if (cmd === "G2" || cmd === "G3") {
      const px = param(words, "X");
      const py = param(words, "Y");
      const pe = param(words, "E");
      const i = param(words, "I") ?? 0;
      const j = param(words, "J") ?? 0;
      const nx = px === null ? x : absolute ? px : x + px;
      const ny = py === null ? y : absolute ? py : y + py;
      let de = 0;
      if (pe !== null) {
        de = absoluteE ? pe - e : pe;
        e = absoluteE ? pe : e + pe;
      }
      const cx = x + i;
      const cy = y + j;
      const r = Math.hypot(i, j);
      const a0 = Math.atan2(y - cy, x - cx);
      let a1 = Math.atan2(ny - cy, nx - cx);
      const ccw = cmd === "G3";
      if (ccw && a1 <= a0) a1 += 2 * Math.PI;
      if (!ccw && a1 >= a0) a1 -= 2 * Math.PI;
      const steps = Math.max(2, Math.ceil((Math.abs(a1 - a0) * r) / ARC_STEP_MM));
      for (let s = 1; s <= steps; s++) {
        const a = a0 + ((a1 - a0) * s) / steps;
        const sx = s === steps ? nx : cx + r * Math.cos(a);
        const sy = s === steps ? ny : cy + r * Math.sin(a);
        if (de > 0) extrude(sx, sy, z);
        x = sx;
        y = sy;
      }
    } else if (cmd === "G90") absolute = true;
    else if (cmd === "G91") absolute = false;
    else if (cmd === "M82") absoluteE = true;
    else if (cmd === "M83") absoluteE = false;
    else if (cmd === "G92") {
      const pe = param(words, "E");
      if (pe !== null) e = pe;
    } else if (cmd.length > 1 && cmd.charCodeAt(0) === 84 /* T */) {
      const t = Number(cmd.slice(1));
      if (Number.isInteger(t) && t >= 0 && t < 64) tool = t;
    }
  }
  layerStart.push(out.n);
  return {
    count: out.n,
    ends: out.ends.subarray(0, out.n * 6),
    width: out.width.subarray(0, out.n),
    height: out.height.subarray(0, out.n),
    feature: out.feature.subarray(0, out.n),
    tool: out.tool.subarray(0, out.n),
    layerStart,
    layerZ: layerZs,
    features: [...featureSeen].sort((a, b) => a - b),
    tools: [...toolSeen].sort((a, b) => a - b),
    bounds: out.n ? { min, max } : { min: [0, 0, 0], max: [0, 0, 0] },
    estimatedSeconds,
  };
}

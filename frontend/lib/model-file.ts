import { unzipSync } from "fflate";

/**
 * Reading the part out of a 3MF or an STL, for the Lab to show before it
 * is sliced.
 *
 * Unlike `threemf-mesh.ts`, which reads what the generators write, this
 * takes files saved by Bambu Studio and Orca: meshes in files of their
 * own (`3D/Objects/…`), several plates, a filament per part, and colours
 * painted on the surface. Those files can hold two hundred megabytes of
 * XML, more than is sane to turn into a string, so the vertices and
 * triangles are read straight from the bytes.
 */

export type ModelMesh = {
  /** xyz triples, placed as the file places them. */
  positions: Float32Array;
  /** Triangles, those of one filament together. */
  indices: Uint32Array;
  groups: { slot: number; start: number; count: number }[];
};

export type ModelPlate = {
  plate: number;
  names: string[];
  meshes: ModelMesh[];
  min: [number, number, number];
  max: [number, number, number];
};

type Affine = number[];
const IDENTITY: Affine = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0];

type RawMesh = {
  vertices: Float32Array;
  triangles: Uint32Array;
  /** The filament painted on each triangle; 0 for the part's own. */
  painted: Uint8Array | null;
};
type RawObject = { mesh: RawMesh | null; components: { path: string; id: string; transform: Affine }[] };
type Item = { id: string; transform: Affine };

class Floats {
  data = new Float32Array(3 * 4096);
  n = 0;
  push(v: number) {
    if (this.n === this.data.length) {
      const next = new Float32Array(this.data.length * 2);
      next.set(this.data);
      this.data = next;
    }
    this.data[this.n++] = v;
  }
}

class Ints {
  data = new Uint32Array(3 * 4096);
  n = 0;
  push(v: number) {
    if (this.n === this.data.length) {
      const next = new Uint32Array(this.data.length * 2);
      next.set(this.data);
      this.data = next;
    }
    this.data[this.n++] = v;
  }
}

const LT = 60;
const GT = 62;
const QUOTE = 34;
const EQUALS = 61;

function ascii(bytes: Uint8Array, from: number, to: number): string {
  let out = "";
  for (let i = from; i < to; i++) out += String.fromCharCode(bytes[i]);
  return out;
}

/** A decimal number, without making a string of it. */
function numberAt(bytes: Uint8Array, from: number, to: number): number {
  let i = from;
  let sign = 1;
  if (bytes[i] === 45) {
    sign = -1;
    i++;
  }
  let value = 0;
  let scale = 0;
  for (; i < to; i++) {
    const c = bytes[i];
    if (c >= 48 && c <= 57) {
      value = value * 10 + (c - 48);
      if (scale) scale *= 10;
    } else if (c === 46) scale = 1;
    else return Number(ascii(bytes, from, to)); // an exponent, a plus sign
  }
  return (sign * value) / (scale || 1);
}

/**
 * The filament painted on most of a triangle; 0 when none is.
 *
 * The value is a tree written backwards, four bits a node: the low two
 * say into how many the triangle is split (0 for a leaf), the high two a
 * leaf's filament, 3 meaning "3 plus the next four bits". A split
 * triangle is drawn whole, in the filament that covers most of it.
 */
export function paintedSlot(code: string): number {
  let at = code.length - 1;
  const nibble = () => (at >= 0 ? parseInt(code[at--], 16) || 0 : 0);
  const area = new Map<number, number>();
  const visit = (share: number, depth: number) => {
    const node = nibble();
    const split = node & 3;
    if (split === 0) {
      let state = node >> 2;
      if (state === 3) state += nibble();
      area.set(state, (area.get(state) ?? 0) + share);
    } else if (depth < 12) {
      for (let child = 0; child <= split; child++) visit(share / (split + 1), depth + 1);
    }
  };
  visit(1, 0);
  let best = 0;
  let most = -1;
  for (const [state, share] of area) {
    if (share > most) {
      best = state;
      most = share;
    }
  }
  return best;
}

function attributes(tag: string): Map<string, string> {
  const out = new Map<string, string>();
  for (const [, name, value] of tag.matchAll(/([\w:]+)\s*=\s*"([^"]*)"/g)) {
    out.set(name.slice(name.indexOf(":") + 1), value);
  }
  return out;
}

function affine(value: string | undefined): Affine {
  const m = (value ?? "").trim().split(/\s+/).map(Number);
  return m.length === 12 && m.every(Number.isFinite) ? m : IDENTITY;
}

/** `a` then `b`: a point goes through `a` first. */
function compose(a: Affine, b: Affine): Affine {
  const out: number[] = [];
  for (let r = 0; r < 4; r++) {
    for (let c = 0; c < 3; c++) {
      out.push(a[r * 3] * b[c] + a[r * 3 + 1] * b[3 + c] + a[r * 3 + 2] * b[6 + c] + (r === 3 ? b[9 + c] : 0));
    }
  }
  return out;
}

/** One `.model` file: its objects and, in the main one, what is placed. */
function readModel(bytes: Uint8Array, path: string): { objects: Map<string, RawObject>; items: Item[] } {
  const objects = new Map<string, RawObject>();
  const items: Item[] = [];
  let object: RawObject | null = null;
  let vertices = new Floats();
  let triangles = new Ints();
  let painted: number[] | null = null;
  let codes = new Map<string, number>();

  let i = bytes.indexOf(LT);
  while (i >= 0) {
    // Vertices and triangles are all but a handful of the tags.
    const vertex = bytes[i + 1] === 118 && bytes[i + 7] === 32; // "<vertex "
    const triangle = bytes[i + 1] === 116 && bytes[i + 9] === 32; // "<triangle "
    if (object && (vertex || triangle)) {
      let x = 0;
      let y = 0;
      let z = 0;
      let paint = 0;
      let at = i + (vertex ? 7 : 9);
      while (at < bytes.length && bytes[at] !== GT) {
        if (bytes[at] !== EQUALS) {
          at++;
          continue;
        }
        const start = at + 2;
        let end = start;
        while (end < bytes.length && bytes[end] !== QUOTE) end++;
        const last = bytes[at - 1]; // x y z, or 1 2 3 of v1 v2 v3
        if (vertex) {
          if (last === 120) x = numberAt(bytes, start, end);
          else if (last === 121) y = numberAt(bytes, start, end);
          else if (last === 122) z = numberAt(bytes, start, end);
        } else if (bytes[at - 2] === 118) {
          if (last === 49) x = numberAt(bytes, start, end);
          else if (last === 50) y = numberAt(bytes, start, end);
          else if (last === 51) z = numberAt(bytes, start, end);
        } else if (last === 114 && bytes[at - 11] === 112) {
          const code = ascii(bytes, start, end); // paint_color
          paint = codes.get(code) ?? -1;
          if (paint < 0) {
            paint = paintedSlot(code);
            codes.set(code, paint);
          }
        }
        at = end + 1;
      }
      if (vertex) {
        vertices.push(x);
        vertices.push(y);
        vertices.push(z);
      } else {
        if (paint && !painted) painted = new Array(triangles.n / 3).fill(0);
        painted?.push(paint);
        triangles.push(x);
        triangles.push(y);
        triangles.push(z);
      }
      i = bytes.indexOf(LT, at);
      continue;
    }
    let end = i + 1;
    while (end < bytes.length && bytes[end] !== GT) end++;
    const tag = ascii(bytes, i + 1, Math.min(end, i + 4000));
    const name = tag.match(/^\/?(?:\w+:)?(\w+)/)?.[1] ?? "";
    if (tag.startsWith("/")) {
      if (name === "mesh" && object) {
        object.mesh = {
          vertices: vertices.data.subarray(0, vertices.n),
          triangles: triangles.data.subarray(0, triangles.n),
          painted: painted && Uint8Array.from(painted),
        };
        vertices = new Floats();
        triangles = new Ints();
        painted = null;
        codes = new Map();
      } else if (name === "object") object = null;
    } else if (name === "object") {
      object = { mesh: null, components: [] };
      objects.set(attributes(tag).get("id") ?? "", object);
    } else if (name === "component" && object) {
      const a = attributes(tag);
      object.components.push({
        path: a.get("path")?.replace(/^\//, "") ?? path,
        id: a.get("objectid") ?? "",
        transform: affine(a.get("transform")),
      });
    } else if (name === "item") {
      const a = attributes(tag);
      if (a.get("printable") !== "0") items.push({ id: a.get("objectid") ?? "", transform: affine(a.get("transform")) });
    }
    i = bytes.indexOf(LT, end);
  }
  return { objects, items };
}

type ObjectSettings = { name: string; slot: number; parts: Map<string, { slot: number | null; shown: boolean }> };

/** Which filament each part prints with, and which plate each object is on. */
function readSettings(xml: string) {
  const meta = (body: string, key: string) =>
    body.match(new RegExp(`<metadata\\s+key="${key}"\\s+value="([^"]*)"`))?.[1] ?? null;
  const objects = new Map<string, ObjectSettings>();
  for (const [, id, body] of xml.matchAll(/<object\s+id="(\d+)"[^>]*>([\s\S]*?)<\/object>/g)) {
    const parts = new Map<string, { slot: number | null; shown: boolean }>();
    for (const [, attrs, part] of body.matchAll(/<part\s([^>]*)>([\s\S]*?)<\/part>/g)) {
      const a = attributes(attrs);
      const slot = Number(meta(part, "extruder"));
      // Modifiers, blockers and cut-outs are not printed as parts.
      parts.set(a.get("id") ?? "", { slot: slot || null, shown: (a.get("subtype") ?? "normal_part") === "normal_part" });
    }
    const own = body.replace(/<part\s[\s\S]*?<\/part>/g, "");
    objects.set(id, { name: meta(own, "name") ?? "", slot: Number(meta(own, "extruder")) || 1, parts });
  }
  const plates: { plate: number; instances: Set<string> }[] = [];
  for (const [, body] of xml.matchAll(/<plate>([\s\S]*?)<\/plate>/g)) {
    const instances = new Set<string>();
    for (const [, instance] of body.matchAll(/<model_instance>([\s\S]*?)<\/model_instance>/g)) {
      instances.add(`${meta(instance, "object_id")}:${meta(instance, "instance_id") ?? 0}`);
    }
    plates.push({ plate: Number(meta(body, "plater_id")) || plates.length + 1, instances });
  }
  return { objects, plates };
}

function emptyPlate(plate: number): ModelPlate {
  return { plate, names: [], meshes: [], min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity] };
}

function addMesh(plate: ModelPlate, raw: RawMesh, m: Affine, own: number) {
  const positions = new Float32Array(raw.vertices.length);
  for (let i = 0; i < positions.length; i += 3) {
    const x = raw.vertices[i];
    const y = raw.vertices[i + 1];
    const z = raw.vertices[i + 2];
    for (let axis = 0; axis < 3; axis++) {
      const v = x * m[axis] + y * m[3 + axis] + z * m[6 + axis] + m[9 + axis];
      positions[i + axis] = v;
      if (v < plate.min[axis]) plate.min[axis] = v;
      if (v > plate.max[axis]) plate.max[axis] = v;
    }
  }
  const count = raw.triangles.length / 3;
  const slotOf = (t: number) => raw.painted?.[t] || own;
  const sizes = new Map<number, number>();
  for (let t = 0; t < count; t++) sizes.set(slotOf(t), (sizes.get(slotOf(t)) ?? 0) + 3);
  const groups: ModelMesh["groups"] = [];
  const next = new Map<number, number>();
  let start = 0;
  for (const [slot, size] of [...sizes].sort((a, b) => a[0] - b[0])) {
    groups.push({ slot, start, count: size });
    next.set(slot, start);
    start += size;
  }
  const indices = new Uint32Array(raw.triangles.length);
  for (let t = 0; t < count; t++) {
    const slot = slotOf(t);
    const at = next.get(slot) as number;
    indices[at] = raw.triangles[t * 3];
    indices[at + 1] = raw.triangles[t * 3 + 1];
    indices[at + 2] = raw.triangles[t * 3 + 2];
    next.set(slot, at + 3);
  }
  plate.meshes.push({ positions, indices, groups });
}

export function parseThreeMf(buffer: ArrayBuffer): ModelPlate[] {
  const entries = unzipSync(new Uint8Array(buffer), {
    filter: (f) => /\.model$/i.test(f.name) || f.name === "Metadata/model_settings.config",
  });
  const main = Object.keys(entries).find((k) => /(^|\/)3dmodel\.model$/i.test(k));
  if (!main) throw new Error("no model");
  const read = new Map<string, ReturnType<typeof readModel>>();
  const file = (path: string) => {
    let known = read.get(path);
    if (!known) {
      known = entries[path] ? readModel(entries[path], path) : { objects: new Map(), items: [] };
      delete entries[path]; // the bytes are no longer needed
      read.set(path, known);
    }
    return known;
  };
  const { items } = file(main);
  const config = entries["Metadata/model_settings.config"];
  const settings = readSettings(config ? new TextDecoder().decode(config) : "");
  const plates = settings.plates.length > 0 ? settings.plates.map((p) => emptyPlate(p.plate)) : [emptyPlate(1)];

  const seen = new Map<string, number>();
  for (const item of items) {
    const instance = seen.get(item.id) ?? 0;
    seen.set(item.id, instance + 1);
    const at = settings.plates.findIndex((p) => p.instances.has(`${item.id}:${instance}`));
    if (at < 0 && settings.plates.length > 0) continue; // off every plate, so not printed
    const plate = plates[Math.max(at, 0)];
    const own = settings.objects.get(item.id);
    if (own?.name && !plate.names.includes(own.name)) plate.names.push(own.name);
    const place = (path: string, id: string, transform: Affine, depth: number) => {
      const object = file(path).objects.get(id);
      if (!object || depth > 8) return;
      const part = own?.parts.get(id);
      if (part && !part.shown) return;
      if (object.mesh && object.mesh.triangles.length > 0) {
        addMesh(plate, object.mesh, transform, part?.slot ?? own?.slot ?? 1);
      }
      for (const c of object.components) place(c.path, c.id, compose(c.transform, transform), depth + 1);
    };
    place(main, item.id, item.transform, 0);
  }
  const shown = plates.filter((p) => p.meshes.length > 0);
  if (shown.length === 0) throw new Error("no mesh");
  return shown;
}

export function parseStl(buffer: ArrayBuffer): ModelPlate[] {
  const view = new DataView(buffer);
  let vertices: Float32Array;
  const count = buffer.byteLength >= 84 ? view.getUint32(80, true) : 0;
  if (count > 0 && buffer.byteLength >= 84 + count * 50) {
    vertices = new Float32Array(count * 9);
    for (let t = 0; t < count; t++) {
      for (let k = 0; k < 9; k++) vertices[t * 9 + k] = view.getFloat32(84 + t * 50 + 12 + k * 4, true);
    }
  } else {
    const found = new Floats();
    for (const m of new TextDecoder().decode(buffer).matchAll(/vertex\s+(\S+)\s+(\S+)\s+(\S+)/g)) {
      for (let k = 1; k <= 3; k++) found.push(Number(m[k]));
    }
    vertices = found.data.slice(0, found.n);
  }
  if (vertices.length === 0) throw new Error("no mesh");
  const plate = emptyPlate(1);
  const triangles = Uint32Array.from({ length: vertices.length / 3 }, (_, i) => i);
  addMesh(plate, { vertices, triangles, painted: null }, IDENTITY, 1);
  return [plate];
}

import * as THREE from "three";

import type { Toolpath } from "./gcode";

/** Drawing a toolpath as beads, shared by the viewer and the thumbnails. */

const PALETTE = ["#F2754E", "#3B82F6", "#22C55E", "#EAB308", "#A855F7", "#EC4899", "#14B8A6", "#F97316"];

export function toolColor(tool: number): string {
  return PALETTE[tool % PALETTE.length];
}

/**
 * The colour a filament is drawn in. Near-black is lifted to a dark grey,
 * as Orca does: pure black takes no shading and vanishes on the dark bed.
 */
export function beadColor(hex: string): THREE.Color {
  const c = new THREE.Color(hex);
  const { h, s, l } = c.getHSL({ h: 0, s: 0, l: 0 }, THREE.SRGBColorSpace);
  return l < 0.2 ? c.setHSL(h, s, 0.2, THREE.SRGBColorSpace) : c;
}

/** A bead's cross-section: a flattened octagon, one unit long along +X. */
export function beadGeometry(): THREE.BufferGeometry {
  const sides = 8;
  const ring: [number, number][] = [];
  for (let i = 0; i < sides; i++) {
    const a = (i / sides) * Math.PI * 2 + Math.PI / sides;
    ring.push([Math.cos(a) * 0.5, Math.sin(a) * 0.5]);
  }
  const positions: number[] = [];
  const normals: number[] = [];
  for (let i = 0; i < sides; i++) {
    const [y0, z0] = ring[i];
    const [y1, z1] = ring[(i + 1) % sides];
    const ny = (y0 + y1) / 2;
    const nz = (z0 + z1) / 2;
    const quad = [
      [0, y0, z0],
      [1, y0, z0],
      [1, y1, z1],
      [0, y0, z0],
      [1, y1, z1],
      [0, y1, z1],
    ];
    for (const v of quad) {
      positions.push(...v);
      normals.push(0, ny, nz);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  g.setAttribute("normal", new THREE.Float32BufferAttribute(normals, 3));
  g.computeBoundingSphere();
  return g;
}

/** One instance matrix per segment: a bead of its real width and height. */
export function beadMatrices(path: Toolpath): Float32Array {
  const m = new Float32Array(path.count * 16);
  const e = path.ends;
  for (let i = 0; i < path.count; i++) {
    const o = i * 6;
    let dx = e[o + 3] - e[o];
    let dy = e[o + 4] - e[o + 1];
    let dz = e[o + 5] - e[o + 2];
    const len = Math.hypot(dx, dy, dz) || 1e-6;
    dx /= len;
    dy /= len;
    dz /= len;
    const w = path.width[i];
    const h = path.height[i];
    // Overlap the joints a little, as a real bead does.
    const pad = Math.min(w * 0.35, len);
    // Side axis: horizontal and perpendicular to the move.
    let sx = -dy;
    let sy = dx;
    const sl = Math.hypot(sx, sy) || 1;
    sx /= sl;
    sy /= sl;
    // Up axis: move × side.
    const ux = dy * 0 - dz * sy;
    const uy = dz * sx - dx * 0;
    const uz = dx * sy - dy * sx;
    const k = i * 16;
    m[k] = dx * (len + pad);
    m[k + 1] = dy * (len + pad);
    m[k + 2] = dz * (len + pad);
    m[k + 4] = sx * w;
    m[k + 5] = sy * w;
    m[k + 6] = 0;
    m[k + 8] = ux * h;
    m[k + 9] = uy * h;
    m[k + 10] = uz * h;
    m[k + 12] = e[o] - dx * pad * 0.5;
    m[k + 13] = e[o + 1] - dy * pad * 0.5;
    m[k + 14] = e[o + 2] - h / 2;
    m[k + 15] = 1;
  }
  return m;
}

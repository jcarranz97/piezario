import * as THREE from "three";

import { FEATURES, type Segments } from "./gcode";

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

/**
 * Segments as beads of their real width and height.
 *
 * Every bead is one shared prism, stretched and turned into place by the
 * vertex shader from the segment's two ends. Nothing is worked out per
 * segment here, so the toolpath's own arrays go to the graphics card as
 * they are, and showing "up to here" or another colouring costs nothing.
 */
export type Beads = {
  mesh: THREE.Mesh;
  /** Draw the first ``n`` segments. */
  show(n: number): void;
  dispose(): void;
};

export type ColorMode = "feature" | "filament" | "speed";

const FEATURE_SLOTS = 32;
const TOOL_SLOTS = 64;

/** Colours for a speed, slow to fast. */
export const SPEED_RAMP = ["#2C5BD9", "#18B5C9", "#3FC25B", "#F2D13B", "#F08A24", "#D8322F"];

const VERTEX = `
attribute vec3 iStart;
attribute vec3 iEnd;
attribute float iWidth;
attribute float iHeight;
attribute float iFeature;
attribute float iTool;
attribute float iSpeed;
uniform int uMode;
uniform vec3 uFeature[${FEATURE_SLOTS}];
uniform float uHidden[${FEATURE_SLOTS}];
uniform vec3 uTool[${TOOL_SLOTS}];
uniform vec3 uRamp[${SPEED_RAMP.length}];
uniform vec2 uSpeeds;
varying vec3 vColor;

vec3 ramp(float speed) {
  float at = clamp((speed - uSpeeds.x) / max(uSpeeds.y - uSpeeds.x, 0.001), 0.0, 1.0) * ${(SPEED_RAMP.length - 1).toFixed(1)};
  int low = int(floor(min(at, ${(SPEED_RAMP.length - 2).toFixed(1)})));
  return mix(uRamp[low], uRamp[low + 1], at - float(low));
}

void main() {
  int feature = int(iFeature + 0.5);
  if (uHidden[feature] > 0.5) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0); // off the screen
    return;
  }
  vec3 along = iEnd - iStart;
  float len = max(length(along), 1e-6);
  along /= len;
  // Joints overlap a little, as real beads do.
  float pad = min(iWidth * 0.35, len);
  vec2 flat_ = vec2(-along.y, along.x);
  vec3 side = length(flat_) > 1e-6 ? vec3(normalize(flat_), 0.0) : vec3(1.0, 0.0, 0.0);
  vec3 up = cross(along, side);
  vec3 at = iStart + along * (position.x * (len + pad) - pad * 0.5)
    + side * position.y * iWidth + up * position.z * iHeight;
  at.z -= iHeight * 0.5;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(at, 1.0);

  vec3 color = uMode == 0 ? uFeature[feature] : uMode == 1 ? uTool[int(iTool + 0.5)] : ramp(iSpeed);
  vec3 n = normalize(side * position.y / iWidth + up * position.z / iHeight);
  float sun = max(dot(n, normalize(vec3(-1.0, -2.0, 3.0))), 0.0);
  vec3 sky = mix(vec3(0.091, 0.091, 0.133), vec3(1.0), n.z * 0.5 + 0.5);
  vColor = color * (sky + sun) * 0.51;
}`;

const FRAGMENT = `
varying vec3 vColor;
void main() {
  gl_FragColor = vec4(vColor, 1.0);
  #include <colorspace_fragment>
}`;

/** One material for all the beads of a scene, so they change together. */
export function beadMaterial(speeds: { min: number; max: number }) {
  const list = (n: number) => Array.from({ length: n }, () => new THREE.Color("#bbbbbb"));
  const material = new THREE.ShaderMaterial({
    vertexShader: VERTEX,
    fragmentShader: FRAGMENT,
    uniforms: {
      uMode: { value: 1 },
      uFeature: { value: list(FEATURE_SLOTS) },
      uHidden: { value: new Array(FEATURE_SLOTS).fill(0) },
      uTool: { value: list(TOOL_SLOTS) },
      uRamp: { value: SPEED_RAMP.map((c) => new THREE.Color(c)) },
      uSpeeds: { value: new THREE.Vector2(speeds.min, speeds.max) },
    },
  });
  FEATURES.forEach((f, i) => material.uniforms.uFeature.value[i].set(f.color));
  return {
    material,
    paint(mode: ColorMode, slotColors: (string | null)[], hidden: ReadonlySet<number>) {
      const u = material.uniforms;
      u.uMode.value = mode === "feature" ? 0 : mode === "filament" ? 1 : 2;
      for (let i = 0; i < TOOL_SLOTS; i++) u.uTool.value[i].copy(beadColor(slotColors[i] ?? toolColor(i)));
      for (let i = 0; i < FEATURE_SLOTS; i++) u.uHidden.value[i] = hidden.has(i) ? 1 : 0;
    },
  };
}

/** Segments ``from`` to ``to`` as one mesh. */
export function beads(s: Segments, material: THREE.Material, from = 0, to = s.count): Beads {
  const sides = to - from > 250_000 ? 4 : 8;
  const position: number[] = [];
  const index: number[] = [];
  for (let i = 0; i < sides; i++) {
    const a = ((i + 0.5) / sides) * Math.PI * 2;
    // Wide enough for its flat sides to reach the beads beside and below,
    // or the dark behind a wall shows between them.
    const r = 0.5 / Math.cos(Math.PI / sides);
    for (const x of [0, 1]) position.push(x, Math.cos(a) * r, Math.sin(a) * r);
    const next = (i + 1) % sides;
    index.push(i * 2, next * 2 + 1, i * 2 + 1, i * 2, next * 2, next * 2 + 1);
  }
  const g = new THREE.InstancedBufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(position, 3));
  g.setIndex(index);
  const ends = new THREE.InstancedInterleavedBuffer(s.ends.subarray(from * 6, to * 6), 6);
  g.setAttribute("iStart", new THREE.InterleavedBufferAttribute(ends, 3, 0));
  g.setAttribute("iEnd", new THREE.InterleavedBufferAttribute(ends, 3, 3));
  const one = (name: string, array: Float32Array | Uint8Array) =>
    g.setAttribute(name, new THREE.InstancedBufferAttribute(array.subarray(from, to), 1));
  one("iWidth", s.width);
  one("iHeight", s.height);
  one("iFeature", s.feature);
  one("iTool", s.tool);
  one("iSpeed", s.speed);
  g.instanceCount = to - from;
  const mesh = new THREE.Mesh(g, material);
  mesh.frustumCulled = false; // its real size is only known to the shader
  return {
    mesh,
    show(n) {
      g.instanceCount = Math.max(0, Math.min(n - from, to - from));
      mesh.visible = g.instanceCount > 0;
    },
    dispose: () => g.dispose(),
  };
}

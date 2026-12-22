"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import { useI18n } from "@/i18n/provider";
import { FEATURES, parseGcode, type Toolpath } from "@/lib/gcode";

type Mode = "feature" | "filament";

/**
 * The Lab's preview of a sliced plate (FR-305).
 *
 * Each extruded segment is drawn as a bead of its real width and layer
 * height, one instance of a shared prism, so the print reads the way it
 * does in Orca or Bambu Studio rather than as hair-thin lines. Segments sit
 * in file order, so "up to layer n, move k" is a prefix of the instances
 * and scrubbing costs nothing but a draw count.
 */
export function GcodeViewer({
  url,
  slotColors,
  bed,
}: {
  url: string;
  slotColors: (string | null)[];
  bed: [number, number] | null;
}) {
  const { dict } = useI18n();
  const t = dict.lab.viewer;
  const [path, setPath] = useState<Toolpath | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("filament");
  const [layer, setLayer] = useState(0);
  const [move, setMove] = useState(1);
  const [hidden, setHidden] = useState<Set<number>>(new Set());

  useEffect(() => {
    let cancelled = false;
    setPath(null);
    setError(null);
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(String(r.status));
        return r.text();
      })
      .then((text) => {
        if (cancelled) return;
        const parsed = parseGcode(text);
        setPath(parsed);
        setLayer(Math.max(parsed.layerStart.length - 2, 0));
        setMove(1);
      })
      .catch(() => !cancelled && setError(t.failed));
    return () => {
      cancelled = true;
    };
  }, [url, t.failed]);

  const layers = path ? path.layerStart.length - 1 : 0;
  const layerFrom = path ? path.layerStart[layer] : 0;
  const layerTo = path ? path.layerStart[layer + 1] : 0;
  const visible = path ? layerFrom + Math.round((layerTo - layerFrom) * move) : 0;

  return (
    <div className="flex flex-col gap-2">
      <div className="relative h-[560px] overflow-hidden rounded-xl border border-separator bg-[#2b2d31]">
        {path ? (
          <Scene path={path} visible={visible} mode={mode} hidden={hidden} slotColors={slotColors} bed={bed} />
        ) : (
          <p className="absolute inset-0 grid place-items-center text-sm text-white/70">{error ?? t.loading}</p>
        )}
        {path && layers > 0 && (
          <div className="absolute inset-y-4 right-3 flex flex-col items-center gap-2 text-xs text-white">
            <span className="rounded bg-black/50 px-1.5 py-0.5 tabular-nums">
              {layer + 1} · {path.layerZ[layer]?.toFixed(2)} mm
            </span>
            <input
              type="range"
              min={0}
              max={layers - 1}
              value={layer}
              onChange={(e) => {
                setLayer(Number(e.target.value));
                setMove(1);
              }}
              aria-label={t.layer}
              className="flex-1 accent-[#00ae42] [direction:rtl] [writing-mode:vertical-lr]"
            />
            <span className="rounded bg-black/50 px-1.5 py-0.5">1</span>
          </div>
        )}
        {path && (
          <div className="absolute inset-x-4 bottom-3 right-16 flex items-center gap-2">
            <input
              type="range"
              min={0}
              max={1000}
              value={Math.round(move * 1000)}
              onChange={(e) => setMove(Number(e.target.value) / 1000)}
              aria-label={t.moves}
              className="flex-1 accent-[#00ae42]"
            />
          </div>
        )}
      </div>
      {path && (
        <div className="flex flex-wrap items-start gap-4 text-xs">
          <div className="flex overflow-hidden rounded-lg border border-separator">
            {(["filament", "feature"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`px-2.5 py-1 ${mode === m ? "bg-accent text-accent-foreground" : "hover:bg-default"}`}
              >
                {t.modes[m]}
              </button>
            ))}
          </div>
          <ul className="flex flex-wrap gap-x-3 gap-y-1">
            {mode === "feature"
              ? path.features.map((f) => (
                  <li key={f}>
                    <button
                      type="button"
                      className={`flex items-center gap-1.5 ${hidden.has(f) ? "opacity-40 line-through" : ""}`}
                      onClick={() =>
                        setHidden((h) => {
                          const next = new Set(h);
                          if (next.has(f)) next.delete(f);
                          else next.add(f);
                          return next;
                        })
                      }
                    >
                      <span className="size-3 rounded-sm border border-separator" style={{ background: FEATURES[f].color }} />
                      {t.features[FEATURES[f].name] ?? FEATURES[f].name}
                    </button>
                  </li>
                ))
              : path.tools.map((tool) => (
                  <li key={tool} className="flex items-center gap-1.5">
                    <span
                      className="size-3 rounded-full border border-separator"
                      style={{ background: slotColors[tool] ?? toolColor(tool) }}
                    />
                    {t.slot.replace("{n}", String(tool + 1))}
                  </li>
                ))}
          </ul>
        </div>
      )}
    </div>
  );
}

const PALETTE = ["#F2754E", "#3B82F6", "#22C55E", "#EAB308", "#A855F7", "#EC4899", "#14B8A6", "#F97316"];

function toolColor(tool: number): string {
  return PALETTE[tool % PALETTE.length];
}

/**
 * The colour a filament is drawn in. Near-black is lifted to a dark grey,
 * as Orca does: pure black takes no shading and vanishes on the dark bed.
 */
function beadColor(hex: string): THREE.Color {
  const c = new THREE.Color(hex);
  const { h, s, l } = c.getHSL({ h: 0, s: 0, l: 0 }, THREE.SRGBColorSpace);
  return l < 0.2 ? c.setHSL(h, s, 0.2, THREE.SRGBColorSpace) : c;
}

/** A bead's cross-section: a flattened octagon, one unit long along +X. */
function beadGeometry(): THREE.BufferGeometry {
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

function Scene({
  path,
  visible,
  mode,
  hidden,
  slotColors,
  bed,
}: {
  path: Toolpath;
  visible: number;
  mode: Mode;
  hidden: Set<number>;
  slotColors: (string | null)[];
  bed: [number, number] | null;
}) {
  const mountRef = useRef<HTMLDivElement>(null);
  const meshRef = useRef<THREE.InstancedMesh | null>(null);
  const renderRef = useRef<(() => void) | null>(null);

  // The instances are laid out once per file.
  const matrices = useMemo(() => {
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
  }, [path]);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(mount.clientWidth, mount.clientHeight);
    mount.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#2b2d31");
    scene.add(new THREE.HemisphereLight("#ffffff", "#555566", 1.6));
    const sun = new THREE.DirectionalLight("#ffffff", 1.6);
    sun.position.set(-1, -2, 3);
    scene.add(sun);

    const [bw, bh] = bed ?? [Math.max(path.bounds.max[0], 220), Math.max(path.bounds.max[1], 220)];
    const plate = new THREE.Mesh(
      new THREE.PlaneGeometry(bw, bh),
      new THREE.MeshLambertMaterial({ color: "#3a3d44" }),
    );
    plate.position.set(bw / 2, bh / 2, -0.02);
    scene.add(plate);
    const grid = new THREE.GridHelper(Math.max(bw, bh), Math.round(Math.max(bw, bh) / 10), "#5a5e68", "#4a4d55");
    grid.rotation.x = Math.PI / 2;
    grid.position.set(Math.max(bw, bh) / 2, Math.max(bw, bh) / 2, -0.01);
    scene.add(grid);

    const mesh = new THREE.InstancedMesh(beadGeometry(), new THREE.MeshLambertMaterial(), Math.max(path.count, 1));
    mesh.instanceMatrix.array.set(matrices);
    mesh.instanceMatrix.needsUpdate = true;
    mesh.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(Math.max(path.count, 1) * 3), 3);
    mesh.frustumCulled = false;
    scene.add(mesh);
    meshRef.current = mesh;

    const { min, max } = path.bounds;
    const center = new THREE.Vector3((min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2);
    const size = Math.max(max[0] - min[0], max[1] - min[1], max[2] - min[2], 20);
    const camera = new THREE.PerspectiveCamera(35, mount.clientWidth / mount.clientHeight, 0.1, 5000);
    camera.up.set(0, 0, 1);
    camera.position.set(center.x + size * 0.9, center.y - size * 1.6, center.z + size * 1.2);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(center);
    controls.update();

    const render = () => renderer.render(scene, camera);
    renderRef.current = render;
    controls.addEventListener("change", render);
    const resize = new ResizeObserver(() => {
      renderer.setSize(mount.clientWidth, mount.clientHeight);
      camera.aspect = mount.clientWidth / mount.clientHeight;
      camera.updateProjectionMatrix();
      render();
    });
    resize.observe(mount);
    render();

    return () => {
      resize.disconnect();
      controls.dispose();
      mesh.geometry.dispose();
      (mesh.material as THREE.Material).dispose();
      plate.geometry.dispose();
      (plate.material as THREE.Material).dispose();
      grid.dispose();
      renderer.dispose();
      mount.removeChild(renderer.domElement);
      meshRef.current = null;
      renderRef.current = null;
    };
  }, [path, matrices, bed]);

  // Colours follow the mode; a hidden feature is drawn black-on-nothing by
  // collapsing its instance, which keeps the visible prefix contiguous.
  useEffect(() => {
    const mesh = meshRef.current;
    if (!mesh || !mesh.instanceColor) return;
    const colors = mesh.instanceColor.array as Float32Array;
    const featureColors = FEATURES.map((f) => new THREE.Color(f.color));
    const toolColors = Array.from({ length: 64 }, (_, i) => beadColor(slotColors[i] ?? toolColor(i)));
    const matrix = mesh.instanceMatrix.array as Float32Array;
    for (let i = 0; i < path.count; i++) {
      const c = mode === "feature" ? featureColors[path.feature[i]] : toolColors[path.tool[i]];
      colors[i * 3] = c.r;
      colors[i * 3 + 1] = c.g;
      colors[i * 3 + 2] = c.b;
      const k = i * 16;
      if (hidden.has(path.feature[i])) {
        for (let j = 0; j < 12; j++) matrix[k + j] = 0;
      } else {
        for (let j = 0; j < 12; j++) matrix[k + j] = matrices[k + j];
      }
    }
    mesh.instanceColor.needsUpdate = true;
    mesh.instanceMatrix.needsUpdate = true;
    renderRef.current?.();
  }, [path, mode, hidden, slotColors, matrices]);

  useEffect(() => {
    const mesh = meshRef.current;
    if (!mesh) return;
    mesh.count = visible;
    renderRef.current?.();
  }, [visible]);

  return <div ref={mountRef} className="absolute inset-0" />;
}

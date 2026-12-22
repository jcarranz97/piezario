"use client";

import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import { useI18n } from "@/i18n/provider";
import { FEATURES, type Toolpath } from "@/lib/gcode";
import { loadPlate } from "@/lib/plate-paths";
import { beadColor, beadGeometry, beadMatrices, toolColor } from "@/lib/toolpath-mesh";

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
  plateId,
  slotColors: givenColors,
  bed,
  children,
}: {
  /** The slice file holding the plate's G-code. */
  plateId: string;
  slotColors: (string | null)[];
  bed: [number, number] | null;
  /** Drawn over the top left corner. */
  children?: ReactNode;
}) {
  const { dict } = useI18n();
  const t = dict.lab.viewer;
  const [path, setPath] = useState<Toolpath | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("filament");
  const [layer, setLayer] = useState(0);
  const [move, setMove] = useState(1);
  const [hidden, setHidden] = useState<Set<number>>(new Set());

  // The same colours are the same array, so nothing is recoloured in vain.
  const colorKey = JSON.stringify(givenColors);
  const slotColors = useMemo(() => JSON.parse(colorKey) as (string | null)[], [colorKey]);

  useEffect(() => {
    let cancelled = false;
    setPath(null);
    setError(null);
    loadPlate(plateId)
      .then((parsed) => {
        if (cancelled) return;
        setPath(parsed);
        setLayer(Math.max(parsed.layerStart.length - 2, 0));
        setMove(1);
      })
      .catch(() => !cancelled && setError(t.failed));
    return () => {
      cancelled = true;
    };
  }, [plateId, t.failed]);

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
        {children && <div className="absolute left-3 top-3 max-h-[calc(100%-4rem)] overflow-y-auto">{children}</div>}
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
  const matrices = useMemo(() => beadMatrices(path), [path]);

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
    // `bed` too: the scene above is rebuilt with it, uncoloured.
  }, [path, mode, hidden, slotColors, matrices, bed]);

  useEffect(() => {
    const mesh = meshRef.current;
    if (!mesh) return;
    mesh.count = visible;
    renderRef.current?.();
  }, [visible, path, matrices, bed]);

  return <div ref={mountRef} className="absolute inset-0" />;
}

import * as THREE from "three";

import { FEATURES, type Toolpath } from "./gcode";
import type { ModelPlate } from "./model-file";
import { modelGroup } from "./model-mesh";
import { beadColor, beadGeometry, beadMatrices, toolColor } from "./toolpath-mesh";

const SIZE = 160;
/** Not the part: the purge line and the prime tower. */
const NOT_PART = new Set(FEATURES.flatMap((f, i) => (f.name === "Custom" || f.name === "Prime tower" ? [i] : [])));

/** A small picture of a plate's part in its filaments' colours. */
export function plateThumbnail(path: Toolpath, slotColors: (string | null)[]): string {
  const matrices = beadMatrices(path);
  const colors = new Float32Array(path.count * 3);
  const palette = Array.from({ length: 64 }, (_, i) => beadColor(slotColors[i] ?? toolColor(i)));
  const box = new THREE.Box3();
  const point = new THREE.Vector3();
  // The part's segments are packed to the front; the rest is not drawn.
  let n = 0;
  for (let i = 0; i < path.count; i++) {
    if (NOT_PART.has(path.feature[i])) continue;
    matrices.copyWithin(n * 16, i * 16, i * 16 + 16);
    palette[path.tool[i]].toArray(colors, n * 3);
    box.expandByPoint(point.fromArray(path.ends, i * 6 + 3));
    n++;
  }
  const mesh = new THREE.InstancedMesh(beadGeometry(), new THREE.MeshLambertMaterial(), 1);
  try {
    mesh.instanceMatrix = new THREE.InstancedBufferAttribute(matrices, 16);
    mesh.instanceColor = new THREE.InstancedBufferAttribute(colors, 3);
    mesh.count = n;
    mesh.frustumCulled = false;
    return snapshot(mesh, box);
  } finally {
    mesh.geometry.dispose();
    (mesh.material as THREE.Material).dispose();
    mesh.dispose();
  }
}

/** The same, of a plate not sliced yet. */
export function modelThumbnail(plate: ModelPlate, slotColors: (string | null)[]): string {
  const model = modelGroup(plate, slotColors);
  try {
    return snapshot(model.group, new THREE.Box3(new THREE.Vector3(...plate.min), new THREE.Vector3(...plate.max)));
  } finally {
    model.dispose();
  }
}

function snapshot(object: THREE.Object3D, box: THREE.Box3): string {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  try {
    renderer.setSize(SIZE, SIZE);
    const scene = new THREE.Scene();
    scene.add(new THREE.HemisphereLight("#ffffff", "#666677", 2));
    const sun = new THREE.DirectionalLight("#ffffff", 1.8);
    sun.position.set(-1, -2, 3);
    scene.add(sun);
    scene.add(object);
    const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 10000);
    camera.up.set(0, 0, 1);
    if (!box.isEmpty()) {
      const sphere = box.getBoundingSphere(new THREE.Sphere());
      const distance = (sphere.radius / Math.sin((camera.fov * Math.PI) / 360)) * 1.02;
      camera.position.copy(sphere.center).addScaledVector(new THREE.Vector3(0.35, -1, 0.75).normalize(), distance);
      camera.lookAt(sphere.center);
    }
    renderer.render(scene, camera);
    return renderer.domElement.toDataURL("image/png");
  } finally {
    renderer.dispose();
    renderer.forceContextLoss(); // browsers allow only a handful at once
  }
}

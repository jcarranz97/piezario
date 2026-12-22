import * as THREE from "three";

import { FEATURES, type Toolpath } from "./gcode";
import type { ModelPlate } from "./model-file";
import { modelGroup } from "./model-mesh";
import { beadMaterial, beads } from "./toolpath-mesh";

const SIZE = 160;
/** Not the part: the purge line and the prime tower. */
const NOT_PART = new Set(FEATURES.flatMap((f, i) => (f.name === "Custom" || f.name === "Prime tower" ? [i] : [])));

/** A small picture of a plate's part in its filaments' colours. */
export function plateThumbnail(path: Toolpath, slotColors: (string | null)[]): string {
  const box = new THREE.Box3();
  const point = new THREE.Vector3();
  for (let i = 0; i < path.count; i++) {
    if (!NOT_PART.has(path.feature[i])) box.expandByPoint(point.fromArray(path.ends, i * 6 + 3));
  }
  const { material, paint } = beadMaterial(path.speeds);
  paint("filament", slotColors, NOT_PART);
  const drawn = beads(path.shell ?? path, material);
  try {
    return snapshot(drawn.mesh, box);
  } finally {
    drawn.dispose();
    material.dispose();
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

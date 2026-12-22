import * as THREE from "three";

import type { ModelPlate } from "./model-file";
import { beadColor, toolColor } from "./toolpath-mesh";

/** A plate's parts as meshes, a material per filament. */
export function modelGroup(plate: ModelPlate, slotColors: (string | null)[]) {
  const group = new THREE.Group();
  const materials = new Map<number, THREE.MeshLambertMaterial>();
  const material = (slot: number) => {
    let m = materials.get(slot);
    if (!m) {
      m = new THREE.MeshLambertMaterial({
        color: beadColor(slotColors[slot - 1] ?? toolColor(slot - 1)),
        flatShading: true, // the edges of a printed part are edges
        side: THREE.DoubleSide,
      });
      materials.set(slot, m);
    }
    return m;
  };
  const geometries = plate.meshes.map((mesh) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(mesh.positions, 3));
    g.setIndex(new THREE.BufferAttribute(mesh.indices, 1));
    mesh.groups.forEach(({ start, count }, i) => g.addGroup(start, count, i));
    group.add(new THREE.Mesh(g, mesh.groups.map(({ slot }) => material(slot))));
    return g;
  });
  return {
    group,
    recolor(colors: (string | null)[]) {
      for (const [slot, m] of materials) m.color.copy(beadColor(colors[slot - 1] ?? toolColor(slot - 1)));
    },
    dispose() {
      for (const g of geometries) g.dispose();
      for (const m of materials.values()) m.dispose();
    },
  };
}

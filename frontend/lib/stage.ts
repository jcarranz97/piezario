import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

type Box = { min: [number, number, number]; max: [number, number, number] };

/** The printer's bed, lights and an orbiting camera on what is on it. */
export function openStage(mount: HTMLElement, bed: [number, number] | null, bounds: Box) {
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

  const { min, max } = bounds;
  const [bw, bh] = bed ?? [Math.max(max[0], 220), Math.max(max[1], 220)];
  const plate = new THREE.Mesh(new THREE.PlaneGeometry(bw, bh), new THREE.MeshLambertMaterial({ color: "#3a3d44" }));
  plate.position.set(bw / 2, bh / 2, -0.02);
  scene.add(plate);
  const side = Math.max(bw, bh);
  const grid = new THREE.GridHelper(side, Math.round(side / 10), "#5a5e68", "#4a4d55");
  grid.rotation.x = Math.PI / 2;
  grid.position.set(side / 2, side / 2, -0.01);
  scene.add(grid);

  const center = new THREE.Vector3((min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2);
  const size = Math.max(max[0] - min[0], max[1] - min[1], max[2] - min[2], 20);
  const camera = new THREE.PerspectiveCamera(35, mount.clientWidth / mount.clientHeight, 0.1, 5000);
  camera.up.set(0, 0, 1);
  camera.position.set(center.x + size * 0.9, center.y - size * 1.6, center.z + size * 1.2);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(center);
  controls.update();

  const render = () => renderer.render(scene, camera);
  controls.addEventListener("change", render);
  const resize = new ResizeObserver(() => {
    renderer.setSize(mount.clientWidth, mount.clientHeight);
    camera.aspect = mount.clientWidth / mount.clientHeight;
    camera.updateProjectionMatrix();
    render();
  });
  resize.observe(mount);

  return {
    scene,
    render,
    close() {
      resize.disconnect();
      controls.dispose();
      plate.geometry.dispose();
      (plate.material as THREE.Material).dispose();
      grid.dispose();
      renderer.dispose();
      mount.removeChild(renderer.domElement);
    },
  };
}

import * as T from 'three';
import {toCreasedNormals} from 'three/addons/utils/BufferGeometryUtils.js';

export function create(canvas) {
  const context = canvas.getContext('webgl2', {alpha: true, antialias: true, preserveDrawingBuffer: true});
  if (!context) return null;
  const renderer = new T.WebGLRenderer({canvas, context, alpha: true, antialias: true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = T.PCFShadowMap;
  const scene = new T.Scene();
  const ortho = new T.OrthographicCamera(-1, 1, 1, -1, 0.1, 10);
  const perspective = new T.PerspectiveCamera(35, 1, 0.1, 10);
  const key = new T.DirectionalLight(0xfff6e8, 2.45);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  Object.assign(key.shadow.camera, {left:-1, right:1, top:1, bottom:-1, near:0.1, far:8});
  key.shadow.camera.updateProjectionMatrix();
  key.shadow.normalBias = 0.002;
  key.shadow.bias = -0.00015;
  const rim = new T.DirectionalLight(0xc3e0ff, 1.15);
  scene.add(key, rim, new T.HemisphereLight(0xf6faff, 0x889ab8, 0.95));

  const satin = new T.MeshStandardMaterial({color:0x81b3d4, roughness:0.42, metalness:0.18,
    side:T.DoubleSide, polygonOffset:true, polygonOffsetFactor:1, polygonOffsetUnits:1});
  const materials = {
    cad:satin, shaded:satin,
    wire:new T.MeshBasicMaterial({color:0x235378, wireframe:true}),
    glass:new T.MeshPhongMaterial({color:0x559ac9, transparent:true, opacity:0.28, depthWrite:false, side:T.DoubleSide}),
    metal:new T.MeshStandardMaterial({color:0xb8c3d0, roughness:0.28, metalness:0.42, side:T.DoubleSide}),
    normals:new T.MeshNormalMaterial({side:T.DoubleSide}),
  };
  const ink = new T.LineBasicMaterial({color:0x18354b, transparent:true, opacity:0.88});
  const solid = new T.Mesh(new T.BufferGeometry(), satin);
  const edges = new T.LineSegments(new T.BufferGeometry(), ink);
  scene.add(solid, edges);
  let previous, width=0, height=0;

  function draw(triangles, w, h, yaw, pitch, zoom, dx, dy, mode, usePerspective) {
    if (width !== w || height !== h) {
      renderer.setSize(w, h, false);
      width=w; height=h;
    }
    if (previous !== triangles) {
      solid.geometry.dispose();
      edges.geometry.dispose();
      previous = triangles;
      if (triangles.length) {
        const geometry = new T.BufferGeometry();
        geometry.setAttribute('position', new T.Float32BufferAttribute(triangles.flat(), 3));
        // Smooth tessellated cylinders, but keep the rims of holes and machined corners sharp.
        solid.geometry = toCreasedNormals(geometry, Math.PI/6);
        edges.geometry = new T.EdgesGeometry(geometry, 30);
      }
    }
    if (!triangles.length) { renderer.clear(); return; }
    solid.material = materials[mode];
    edges.visible = mode === 'cad' || mode === 'glass';
    solid.castShadow = solid.receiveShadow = mode === 'metal' || mode === 'cad' || mode === 'shaded';
    const camera = usePerspective ? perspective : ortho;
    const scale = Math.min(w,h)*0.75*zoom;
    const distance = 3;
    if (usePerspective) {
      camera.aspect = w/h;
      camera.fov = T.MathUtils.radToDeg(2*Math.atan(h/(2*distance*scale)));
    } else {
      camera.right = w/(2*scale); camera.left = -camera.right;
      camera.top = h/(2*scale); camera.bottom = -camera.top;
    }
    camera.setViewOffset(w,h,-dx,-dy,w,h);
    const s=Math.sin(yaw), c=Math.cos(yaw), sp=Math.sin(pitch), cp=Math.cos(pitch);
    camera.position.set(s*cp,-c*cp,sp).multiplyScalar(distance);
    camera.up.set(-s*sp,c*sp,cp);
    camera.lookAt(0,0,0);
    key.position.set(-2.2,3,2.1).applyQuaternion(camera.quaternion);
    rim.position.set(3,0.8,-1).applyQuaternion(camera.quaternion);
    renderer.render(scene,camera);
  }
  function dispose() {
    solid.geometry.dispose(); edges.geometry.dispose(); ink.dispose(); key.shadow.dispose();
    for (const material of new Set(Object.values(materials))) material.dispose();
    renderer.dispose();
  }
  return {draw, dispose};
}

// Three.js 3D model templates for Reel Agent.
// Every frame is a pure function of time t (HyperFrames seeks frames out of order),
// and all randomness is seeded, so the same scene always renders identically.
import * as THREE from "three";

// ── helpers ──────────────────────────────────────────────────
function mulberry32(seed) {
  return function () {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const ease = (x) => 1 - Math.pow(1 - Math.min(1, Math.max(0, x)), 3); // easeOutCubic
const lerp = (a, b, k) => a + (b - a) * k;

let _glowTex = null;
function glowTexture() {
  if (_glowTex) return _glowTex;
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grd.addColorStop(0, "rgba(255,255,255,1)");
  grd.addColorStop(0.25, "rgba(255,255,255,0.55)");
  grd.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grd;
  g.fillRect(0, 0, 128, 128);
  _glowTex = new THREE.CanvasTexture(c);
  return _glowTex;
}
function glow(color, size, opacity = 1) {
  const m = new THREE.SpriteMaterial({ map: glowTexture(), color, transparent: true, opacity,
    blending: THREE.AdditiveBlending, depthWrite: false });
  const s = new THREE.Sprite(m);
  s.scale.setScalar(size);
  return s;
}
function stars(scene, rnd, count = 1600, radius = 60) {
  const pos = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    const u = rnd() * 2 - 1, th = rnd() * Math.PI * 2, r = radius * (0.6 + rnd() * 0.4);
    const s = Math.sqrt(1 - u * u);
    pos.set([r * s * Math.cos(th), r * u, r * s * Math.sin(th)], i * 3);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const pts = new THREE.Points(geo, new THREE.PointsMaterial({ color: 0xffffff, size: 0.12,
    sizeAttenuation: true, transparent: true, opacity: 0.8 }));
  scene.add(pts);
  return pts;
}
function studioLights(scene, color) {
  scene.add(new THREE.AmbientLight(0x404060, 0.6));
  const key = new THREE.DirectionalLight(0xffe2c0, 2.4); key.position.set(5, 4, 6); scene.add(key);
  const rim = new THREE.DirectionalLight(0x88b8ff, 1.6); rim.position.set(-6, 2, -5); scene.add(rim);
  const fill = new THREE.PointLight(new THREE.Color(color), 30, 30); fill.position.set(0, -4, 4); scene.add(fill);
}

// ── templates: each returns update(t) ────────────────────────
const TEMPLATES = {
  planet(scene, camera, p, rnd, D) {
    const c = document.createElement("canvas");
    c.width = 1024; c.height = 512;
    const g = c.getContext("2d");
    const base = new THREE.Color(p.color), acc = new THREE.Color(p.accent);
    for (let y = 0; y < 512; y += 2) {               // gas-giant style bands
      const k = 0.5 + 0.5 * Math.sin(y * 0.045 + Math.sin(y * 0.013) * 3 + rnd() * 0.4);
      const col = base.clone().lerp(acc, k).multiplyScalar(0.75 + rnd() * 0.35);
      g.fillStyle = `#${col.getHexString()}`;
      g.fillRect(0, y, 1024, 2);
    }
    for (let i = 0; i < 40; i++) {                   // storms
      g.fillStyle = `rgba(255,255,255,${0.04 + rnd() * 0.08})`;
      g.beginPath();
      g.ellipse(rnd() * 1024, rnd() * 512, 10 + rnd() * 50, 4 + rnd() * 12, 0, 0, Math.PI * 2);
      g.fill();
    }
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const planet = new THREE.Mesh(new THREE.SphereGeometry(2, 96, 64),
      new THREE.MeshStandardMaterial({ map: tex, roughness: 0.85, metalness: 0.0 }));
    planet.rotation.z = 0.35;
    scene.add(planet);
    const atmo = glow(p.accent, 6.2, 0.35); scene.add(atmo);
    let ring = null;
    if (p.ring !== false) {
      const rc = document.createElement("canvas"); rc.width = 256; rc.height = 4;
      const rg = rc.getContext("2d");
      for (let x = 0; x < 256; x++) {
        const a = (0.15 + 0.55 * Math.abs(Math.sin(x * 0.11) * Math.sin(x * 0.023))) * Math.sin((x / 256) * Math.PI);
        rg.fillStyle = `rgba(255,255,255,${a.toFixed(3)})`; rg.fillRect(x, 0, 1, 4);
      }
      const rtex = new THREE.CanvasTexture(rc);
      const rgeo = new THREE.RingGeometry(2.5, 4.1, 160, 2);
      const ruv = rgeo.attributes.uv, rpos = rgeo.attributes.position;
      for (let i = 0; i < ruv.count; i++) ruv.setXY(i, (Math.hypot(rpos.getX(i), rpos.getY(i)) - 2.5) / 1.6, 0.5);
      ring = new THREE.Mesh(rgeo, new THREE.MeshBasicMaterial({ map: rtex, color: p.accent, side: THREE.DoubleSide,
        transparent: true, depthWrite: false }));
      ring.rotation.x = Math.PI / 2.25; ring.rotation.y = 0.3;
      scene.add(ring);
    }
    const sky = stars(scene, rnd);
    return (t) => {
      const k = ease(t / D);
      planet.rotation.y = t * 0.35;
      sky.rotation.y = t * 0.01;
      camera.position.set(lerp(2, 0, k), lerp(2.5, 1.1, k), lerp(18, 9.5, k));
      camera.lookAt(0, 0, 0);
    };
  },

  atom(scene, camera, p, rnd, D) {
    const nucleus = new THREE.Group();
    const protonMat = new THREE.MeshStandardMaterial({ color: p.color, roughness: 0.4, metalness: 0.1 });
    const neutronMat = new THREE.MeshStandardMaterial({ color: 0xdddddd, roughness: 0.5 });
    for (let i = 0; i < 14; i++) {
      const s = new THREE.Mesh(new THREE.SphereGeometry(0.32, 32, 24), i % 2 ? protonMat : neutronMat);
      s.position.set((rnd() - 0.5) * 0.9, (rnd() - 0.5) * 0.9, (rnd() - 0.5) * 0.9);
      nucleus.add(s);
    }
    scene.add(nucleus);
    scene.add(glow(p.color, 3.2, 0.5));
    const orbits = [];
    for (let i = 0; i < 3; i++) {
      const pivot = new THREE.Group();
      pivot.rotation.set(i * 1.05, i * 0.6, i * 0.4);
      const ring = new THREE.Mesh(new THREE.TorusGeometry(3, 0.02, 8, 200),
        new THREE.MeshBasicMaterial({ color: p.accent, transparent: true, opacity: 0.6 }));
      pivot.add(ring);
      const e = new THREE.Group();
      e.add(new THREE.Mesh(new THREE.SphereGeometry(0.14, 24, 16), new THREE.MeshBasicMaterial({ color: p.accent })));
      e.add(glow(p.accent, 1.1, 0.9));
      pivot.add(e);
      scene.add(pivot);
      orbits.push({ e, speed: 1.6 + i * 0.5, phase: i * 2.1 });
    }
    stars(scene, rnd);
    return (t) => {
      const k = ease(t / D);
      nucleus.rotation.set(t * 0.3, t * 0.45, 0);
      for (const o of orbits) {
        const a = o.phase + t * o.speed;
        o.e.position.set(Math.cos(a) * 3, Math.sin(a) * 3, 0);
      }
      const ang = t * 0.25;
      const r = lerp(15, 8.5, k);
      camera.position.set(Math.sin(ang) * r, lerp(2.5, 1, k), Math.cos(ang) * r);
      camera.lookAt(0, 0, 0);
    };
  },

  dna(scene, camera, p, rnd, D) {
    const helix = new THREE.Group();
    const N = 44, rise = 0.32, R = 1.3;
    const a = new THREE.MeshStandardMaterial({ color: p.color, roughness: 0.35 });
    const b = new THREE.MeshStandardMaterial({ color: p.accent, roughness: 0.35 });
    const rung = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.6, transparent: true, opacity: 0.85 });
    const sGeo = new THREE.SphereGeometry(0.2, 24, 16);
    for (let i = 0; i < N; i++) {
      const ang = i * 0.55, y = (i - N / 2) * rise;
      const p1 = new THREE.Vector3(Math.cos(ang) * R, y, Math.sin(ang) * R);
      const p2 = new THREE.Vector3(Math.cos(ang + Math.PI) * R, y, Math.sin(ang + Math.PI) * R);
      const s1 = new THREE.Mesh(sGeo, a); s1.position.copy(p1); helix.add(s1);
      const s2 = new THREE.Mesh(sGeo, b); s2.position.copy(p2); helix.add(s2);
      const cyl = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, R * 2, 8), rung);
      cyl.position.set(0, y, 0);
      cyl.lookAt(p2); cyl.rotateX(Math.PI / 2);
      helix.add(cyl);
    }
    helix.rotation.z = 0.25;
    scene.add(helix);
    stars(scene, rnd);
    return (t) => {
      const k = ease(t / D);
      helix.rotation.y = t * 0.5;
      camera.position.set(lerp(6, 3.6, k), lerp(-4, 3, t / D), lerp(7, 4.2, k));
      camera.lookAt(0, lerp(-3, 2.5, t / D), 0);
    };
  },

  molecule(scene, camera, p, rnd, D) {
    const mol = new THREE.Group();
    const cols = [p.color, p.accent, 0xffffff, 0x9aa4b5];
    const atoms = [new THREE.Vector3(0, 0, 0)];
    for (let i = 1; i < 11; i++) {
      const parent = atoms[Math.floor(rnd() * atoms.length)];
      const dir = new THREE.Vector3(rnd() - 0.5, rnd() - 0.5, rnd() - 0.5).normalize().multiplyScalar(1.7);
      const pos = parent.clone().add(dir);
      atoms.push(pos);
      const bond = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 1.7, 12),
        new THREE.MeshStandardMaterial({ color: 0xcccccc, roughness: 0.4 }));
      bond.position.copy(parent.clone().add(pos).multiplyScalar(0.5));
      bond.lookAt(pos); bond.rotateX(Math.PI / 2);
      mol.add(bond);
    }
    atoms.forEach((pos, i) => {
      const m = new THREE.Mesh(new THREE.SphereGeometry(i === 0 ? 0.55 : 0.38, 32, 24),
        new THREE.MeshStandardMaterial({ color: cols[i % cols.length], roughness: 0.3, metalness: 0.1 }));
      m.position.copy(pos); mol.add(m);
    });
    const center = new THREE.Box3().setFromObject(mol).getCenter(new THREE.Vector3());
    mol.children.forEach((c) => c.position.sub(center));
    scene.add(mol);
    stars(scene, rnd);
    return (t) => {
      const k = ease(t / D);
      mol.rotation.set(t * 0.25, t * 0.5, 0);
      camera.position.set(0, lerp(1.5, 0.5, k), lerp(12, 7, k));
      camera.lookAt(0, 0, 0);
    };
  },

  galaxy(scene, camera, p, rnd, D) {
    const count = 14000, arms = 4;
    const pos = new Float32Array(count * 3), col = new Float32Array(count * 3);
    const inner = new THREE.Color(p.accent), outer = new THREE.Color(p.color);
    for (let i = 0; i < count; i++) {
      const r = Math.pow(rnd(), 1.6) * 6;
      const arm = (i % arms) / arms * Math.PI * 2;
      const spin = r * 0.9;
      const spread = (rnd() - 0.5) * 0.6 * (1 + r * 0.25);
      pos.set([Math.cos(arm + spin) * r + spread, (rnd() - 0.5) * 0.25 * (1.5 - r / 6),
        Math.sin(arm + spin) * r + (rnd() - 0.5) * 0.6], i * 3);
      const c = inner.clone().lerp(outer, r / 6);
      col.set([c.r, c.g, c.b], i * 3);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
    const gal = new THREE.Points(geo, new THREE.PointsMaterial({ size: 0.05, vertexColors: true,
      transparent: true, blending: THREE.AdditiveBlending, depthWrite: false }));
    scene.add(gal);
    scene.add(glow(p.accent, 3.5, 0.9));
    stars(scene, rnd, 1200, 80);
    return (t) => {
      const k = ease(t / D);
      gal.rotation.y = t * 0.12;
      camera.position.set(0, lerp(9, 3.2, k), lerp(9, 5.5, k));
      camera.lookAt(0, 0, 0);
    };
  },

  blackhole(scene, camera, p, rnd, D) {
    const hole = new THREE.Mesh(new THREE.SphereGeometry(1.2, 64, 48), new THREE.MeshBasicMaterial({ color: 0x000000 }));
    scene.add(hole);
    const c = document.createElement("canvas"); c.width = 512; c.height = 8;
    const g = c.getContext("2d");
    const grd = g.createLinearGradient(0, 0, 512, 0);
    grd.addColorStop(0, "#fff1d0"); grd.addColorStop(0.12, p.accent); grd.addColorStop(0.55, p.color);
    grd.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = grd; g.fillRect(0, 0, 512, 8);
    const tex = new THREE.CanvasTexture(c);
    const diskGeo = new THREE.RingGeometry(1.5, 4.8, 256, 4);
    const uv = diskGeo.attributes.uv, posA = diskGeo.attributes.position;
    for (let i = 0; i < uv.count; i++) {   // map texture radially
      const r = Math.hypot(posA.getX(i), posA.getY(i));
      uv.setXY(i, (r - 1.5) / 3.3, 0.5);
    }
    const disk = new THREE.Mesh(diskGeo, new THREE.MeshBasicMaterial({ map: tex, side: THREE.DoubleSide,
      transparent: true, opacity: 0.8, blending: THREE.AdditiveBlending, depthWrite: false }));
    const tilt = new THREE.Group(); tilt.rotation.x = Math.PI / 2.6; tilt.add(disk); scene.add(tilt);
    const lensed = new THREE.Mesh(diskGeo, disk.material.clone()); // light bent over the top (Interstellar look)
    lensed.material.opacity = 0.3; lensed.scale.setScalar(0.62); scene.add(lensed);
    const halo = new THREE.Mesh(new THREE.TorusGeometry(1.26, 0.025, 16, 200),
      new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.85, blending: THREE.AdditiveBlending }));
    scene.add(halo);
    scene.add(glow(p.accent, 6, 0.08));
    stars(scene, rnd, 2000);
    return (t) => {
      const k = ease(t / D);
      disk.rotation.z = -t * 0.6;
      camera.position.set(lerp(2, 0, k), lerp(2.2, 0.9, k), lerp(17, 11, k));
      camera.lookAt(0, 0, 0);
      halo.lookAt(camera.position);
      lensed.lookAt(camera.position);
      lensed.rotation.z = -t * 0.6;
    };
  },
};

export const TEMPLATE_NAMES = Object.keys(TEMPLATES);

export function build(canvas, opts) {
  const { width, height, duration } = opts;
  const p = { color: "#4f8cff", accent: "#ffb347", ...(opts.params || {}) };
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(1);
  renderer.setSize(width, height, false);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(p.background || "#05060d");
  const aspect = width / height;
  const vfov = aspect < 1 ? (2 * Math.atan(Math.tan((48 * Math.PI) / 360) / aspect) * 180) / Math.PI : 42;
  const camera = new THREE.PerspectiveCamera(vfov, aspect, 0.1, 300);
  studioLights(scene, p.color);
  const rnd = mulberry32(opts.seed || 7);
  const make = TEMPLATES[opts.template] || TEMPLATES.planet;
  const update = make(scene, camera, p, rnd, duration);
  // frame the model in the upper part of a tall video so captions below stay readable
  if (aspect < 1) camera.setViewOffset(width, height, 0, Math.round(height * 0.1), width, height);
  return (t) => { update(t); renderer.render(scene, camera); };
}

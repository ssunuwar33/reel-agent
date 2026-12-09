// Reel Agent 3D scene composer.
// Builds a different animated Three.js world for every scene from a small JSON "scene spec" that
// Claude writes from the script: background world, particles, ground, camera move, up to 4 animated
// objects and an optional cartoon presenter character. Every frame is a pure function of time t
// (HyperFrames seeks frames in any order) and all randomness is seeded.
import * as THREE from "three";
import { build as buildPreset, TEMPLATE_NAMES } from "./scenes3d.js";

// ── helpers ──────────────────────────────────────────────────
function rng(seed) {
  return function () {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const clamp01 = (x) => Math.min(1, Math.max(0, x));
const easeOut = (x) => 1 - Math.pow(1 - clamp01(x), 3);
const easeInOut = (x) => { x = clamp01(x); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };
const easeBack = (x) => { x = clamp01(x); const c = 1.9; return 1 + (c + 1) * Math.pow(x - 1, 3) + c * Math.pow(x - 1, 2); };
const lerp = (a, b, k) => a + (b - a) * k;
const col = (c, d) => new THREE.Color(c || d);
const std = (c, o = {}) => new THREE.MeshStandardMaterial({ color: col(c, "#cccccc"), roughness: 0.45, metalness: 0.05, ...o });
const glowMat = (c, o = 1) => new THREE.MeshBasicMaterial({ color: col(c, "#ffffff"), transparent: true, opacity: o });

let _glow = null;
function glowSprite(color, size, opacity = 1) {
  if (!_glow) {
    const c = document.createElement("canvas"); c.width = c.height = 128;
    const g = c.getContext("2d"); const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    grd.addColorStop(0, "rgba(255,255,255,1)"); grd.addColorStop(0.3, "rgba(255,255,255,0.5)"); grd.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = grd; g.fillRect(0, 0, 128, 128); _glow = new THREE.CanvasTexture(c);
  }
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: _glow, color: col(color), transparent: true, opacity,
    blending: THREE.AdditiveBlending, depthWrite: false }));
  s.scale.setScalar(size); return s;
}
function canvasTexture(w, h, draw) {
  const c = document.createElement("canvas"); c.width = w; c.height = h; draw(c.getContext("2d"), w, h);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}
function mesh(geo, mat, x = 0, y = 0, z = 0) { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); return m; }
function at(o, x, y, z) { o.position.set(x, y, z); return o; }

// ── worlds (backgrounds) ─────────────────────────────────────
const WORLDS = {
  space:      { top: "#02030a", bottom: "#111a44", particles: "stars", ground: "none" },
  sky_day:    { top: "#3b8cff", bottom: "#d6ecff", particles: "none", ground: "grass" },
  sunset:     { top: "#2b1055", bottom: "#ff8a5c", particles: "dust", ground: "none" },
  night_city: { top: "#070b22", bottom: "#27306b", particles: "sparks", ground: "floor" },
  ocean:      { top: "#023e8a", bottom: "#48cae4", particles: "bubbles", ground: "water" },
  desert:     { top: "#e76f51", bottom: "#ffe8c2", particles: "dust", ground: "sand" },
  lab:        { top: "#0f1c2e", bottom: "#3a5a80", particles: "sparks", ground: "grid" },
  forest:     { top: "#0b3d2e", bottom: "#a7d7a0", particles: "fireflies", ground: "grass" },
  snow:       { top: "#5c7fa8", bottom: "#e8f1ff", particles: "snow", ground: "snow" },
  storm:      { top: "#1b1f2a", bottom: "#4b5568", particles: "rain", ground: "none" },
  abstract:   { top: "#3a0ca3", bottom: "#f72585", particles: "dust", ground: "none" },
  studio:     { top: "#1e1e24", bottom: "#4a4a58", particles: "none", ground: "floor" },
};
export const WORLD_NAMES = Object.keys(WORLDS);

function gradientBackground(top, bottom) {
  return canvasTexture(8, 512, (g, w, h) => {
    const grd = g.createLinearGradient(0, 0, 0, h); grd.addColorStop(0, top); grd.addColorStop(1, bottom);
    g.fillStyle = grd; g.fillRect(0, 0, w, h);
  });
}

// ── particles ────────────────────────────────────────────────
function particles(scene, kind, rnd) {
  if (!kind || kind === "none") return () => {};
  const n = { stars: 900, dust: 260, rain: 700, snow: 450, bubbles: 160, sparks: 220, fireflies: 90 }[kind] || 200;
  const base = new Float32Array(n * 3), pos = new Float32Array(n * 3), speed = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const far = kind === "stars";
    base[i * 3] = (rnd() - 0.5) * (far ? 60 : 12);
    base[i * 3 + 1] = (rnd() - 0.5) * (far ? 60 : 16);
    base[i * 3 + 2] = far ? -20 - rnd() * 20 : (rnd() - 0.5) * 8 - 1;
    speed[i] = 0.4 + rnd();
  }
  const look = {
    stars: [0xffffff, 0.1, 0.9], dust: [0xfff1d6, 0.06, 0.55], rain: [0xaecbff, 0.05, 0.6], snow: [0xffffff, 0.09, 0.9],
    bubbles: [0xd8f6ff, 0.12, 0.6], sparks: [0xffc46b, 0.07, 0.95], fireflies: [0xfff59e, 0.12, 0.95],
  }[kind] || [0xffffff, 0.08, 0.7];
  const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const pts = new THREE.Points(geo, new THREE.PointsMaterial({ color: look[0], size: look[1], transparent: true,
    opacity: look[2], depthWrite: false, blending: kind === "sparks" || kind === "fireflies" ? THREE.AdditiveBlending : THREE.NormalBlending }));
  scene.add(pts);
  const H = 16;
  return (t) => {
    for (let i = 0; i < n; i++) {
      let x = base[i * 3], y = base[i * 3 + 1], z = base[i * 3 + 2]; const s = speed[i];
      if (kind === "stars") { x += Math.sin(t * 0.05) * 0.5; }
      else if (kind === "rain") { y = ((y - t * 9 * s) % H + H * 1.5) % H - H / 2; }
      else if (kind === "snow") { y = ((y - t * 0.8 * s) % H + H * 1.5) % H - H / 2; x += Math.sin(t * s + i) * 0.3; }
      else if (kind === "bubbles" || kind === "sparks") { y = ((y + t * (kind === "sparks" ? 1.6 : 0.9) * s) % H + H * 1.5) % H - H / 2; x += Math.sin(t * 2 * s + i) * 0.12; }
      else if (kind === "dust") { y += Math.sin(t * 0.3 * s + i) * 0.4; x += Math.cos(t * 0.25 * s + i) * 0.4; }
      else if (kind === "fireflies") { x += Math.sin(t * 0.7 * s + i) * 0.8; y += Math.cos(t * 0.5 * s + i * 2) * 0.6; }
      pos[i * 3] = x; pos[i * 3 + 1] = y; pos[i * 3 + 2] = z;
    }
    geo.attributes.position.needsUpdate = true;
    if (kind === "fireflies" || kind === "stars") pts.material.opacity = look[2] * (0.75 + 0.25 * Math.sin(t * 3));
  };
}

// ── ground ───────────────────────────────────────────────────
function ground(scene, kind, colors) {
  if (!kind || kind === "none") return () => {};
  const y = -2.6;
  if (kind === "grid") {
    const g = new THREE.GridHelper(40, 40, 0x5ee7ff, 0x24507a); g.position.y = y; scene.add(g);
    return (t) => { g.position.z = (t * 0.8) % 1; };
  }
  if (kind === "water") {
    const geo = new THREE.PlaneGeometry(40, 30, 48, 36); geo.rotateX(-Math.PI / 2);
    const m = mesh(geo, std(colors.bottom || "#48cae4", { roughness: 0.15, metalness: 0.3, transparent: true, opacity: 0.85, flatShading: true }), 0, y, -6);
    scene.add(m); const p = geo.attributes.position; const base = Float32Array.from(p.array);
    return (t) => {
      for (let i = 0; i < p.count; i++) {
        const x = base[i * 3], z = base[i * 3 + 2];
        p.array[i * 3 + 1] = Math.sin(x * 0.6 + t * 1.6) * 0.18 + Math.cos(z * 0.5 + t * 1.2) * 0.14;
      }
      p.needsUpdate = true; geo.computeVertexNormals();
    };
  }
  const c = { grass: "#5fa64a", sand: "#e9c46a", floor: "#2b2d42", snow: "#f4f8ff" }[kind] || "#777777";
  const m = mesh(new THREE.CircleGeometry(30, 48), std(c, { roughness: 0.9 }), 0, y, -4);
  m.rotation.x = -Math.PI / 2; scene.add(m);
  return () => {};
}

// ── camera moves ─────────────────────────────────────────────
function cameraMove(camera, kind, D, rnd) {
  const target = new THREE.Vector3(0, 0.2, 0);
  return (t) => {
    const k = easeInOut(t / D);
    let x = 0, y = 0.6, z = 8.2;
    switch (kind) {
      case "dolly_out": z = lerp(6.6, 9, k); break;
      case "orbit": { const a = lerp(-0.45, 0.45, k); x = Math.sin(a) * 8.2; z = Math.cos(a) * 8.2; break; }
      case "pan_left": x = lerp(1.4, -1.4, k); break;
      case "pan_right": x = lerp(-1.4, 1.4, k); break;
      case "rise": y = lerp(-0.6, 1.6, k); z = 8.4; break;
      case "crane_down": y = lerp(3.2, 0.6, k); z = lerp(9.5, 8, k); break;
      case "shake": x = Math.sin(t * 13) * 0.04 + Math.sin(t * 7.3) * 0.03; y = 0.6 + Math.cos(t * 11) * 0.04; z = lerp(8.6, 7.8, k); break;
      case "dolly_in": default: z = lerp(9.2, 6.9, k); break;
    }
    camera.position.set(x, y, z); camera.lookAt(target);
  };
}

// ── objects (each returns {group, update(t)}) ───────────────
function sphereTex(base, accent, rnd, kind) {
  return canvasTexture(512, 256, (g, w, h) => {
    g.fillStyle = base; g.fillRect(0, 0, w, h);
    if (kind === "earth") {
      g.fillStyle = accent || "#3aa655";
      for (let i = 0; i < 26; i++) { g.beginPath(); g.ellipse(rnd() * w, 40 + rnd() * (h - 80), 20 + rnd() * 60, 10 + rnd() * 35, rnd() * 3, 0, 7); g.fill(); }
      g.fillStyle = "rgba(255,255,255,0.85)"; g.fillRect(0, 0, w, 14); g.fillRect(0, h - 14, w, 14);
    } else if (kind === "moon") {
      for (let i = 0; i < 60; i++) { g.fillStyle = `rgba(0,0,0,${0.06 + rnd() * 0.12})`; g.beginPath(); g.arc(rnd() * w, rnd() * h, 3 + rnd() * 16, 0, 7); g.fill(); }
    } else {
      for (let y = 0; y < h; y += 3) { g.fillStyle = `rgba(255,255,255,${0.05 + 0.08 * Math.sin(y * 0.07 + rnd())})`; g.fillRect(0, y, w, 3); }
    }
  });
}

function labelPlane(text, color, accent) {
  const t = String(text || "").slice(0, 28);
  const fs = t.length > 14 ? 74 : 104;
  const tex = canvasTexture(1024, 256, (g, w, h) => {
    g.font = `900 ${fs}px Inter, "DejaVu Sans", sans-serif`; g.textAlign = "center"; g.textBaseline = "middle";
    const tw = Math.min(w - 40, g.measureText(t).width + 90);
    g.fillStyle = accent || "rgba(0,0,0,0.55)";
    const r = 54, x0 = (w - tw) / 2, y0 = 36, bh = h - 72;
    g.beginPath(); g.moveTo(x0 + r, y0); g.arcTo(x0 + tw, y0, x0 + tw, y0 + bh, r); g.arcTo(x0 + tw, y0 + bh, x0, y0 + bh, r);
    g.arcTo(x0, y0 + bh, x0, y0, r); g.arcTo(x0, y0, x0 + tw, y0, r); g.fill();
    g.fillStyle = color || "#ffffff"; g.fillText(t, w / 2, h / 2 + 4);
  });
  const m = mesh(new THREE.PlaneGeometry(3.4, 0.85), new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, depthTest: false }));
  m.renderOrder = 10; return m;
}

function gearShape(teeth = 10, r1 = 0.75, r2 = 0.95) {
  const s = new THREE.Shape();
  for (let i = 0; i < teeth * 2; i++) {
    const a0 = (i / (teeth * 2)) * Math.PI * 2, a1 = ((i + 1) / (teeth * 2)) * Math.PI * 2, r = i % 2 ? r1 : r2;
    if (i === 0) s.moveTo(Math.cos(a0) * r, Math.sin(a0) * r);
    s.lineTo(Math.cos(a0) * r, Math.sin(a0) * r); s.lineTo(Math.cos(a1) * r, Math.sin(a1) * r);
  }
  const hole = new THREE.Path(); hole.absarc(0, 0, 0.28, 0, Math.PI * 2, true); s.holes.push(hole); return s;
}

const OBJECTS = {
  earth: (c, a, r) => { const g = new THREE.Group(); g.add(mesh(new THREE.SphereGeometry(1, 48, 32), std("#fff", { map: sphereTex(c || "#1e6fd9", a || "#3aa655", r, "earth") }))); g.add(glowSprite("#7fc8ff", 3.2, 0.35)); return { g, spin: 0.35 }; },
  sun: (c) => { const g = new THREE.Group(); g.add(mesh(new THREE.SphereGeometry(1, 40, 28), glowMat(c || "#ffcc33"))); g.add(glowSprite(c || "#ffb000", 4.2, 0.8)); return { g, pulse: 0.05 }; },
  moon: (c, a, r) => ({ g: mesh(new THREE.SphereGeometry(0.9, 40, 28), std("#fff", { map: sphereTex(c || "#c9c9c9", null, r, "moon"), roughness: 1 })), spin: 0.2 }),
  planet: (c, a, r) => { const g = new THREE.Group(); g.add(mesh(new THREE.SphereGeometry(0.95, 40, 28), std("#fff", { map: sphereTex(c || "#d98b3a", a, r, "bands") })));
    const ring = mesh(new THREE.RingGeometry(1.25, 1.75, 64), glowMat(a || "#f3d9a4", 0.55)); ring.material.side = THREE.DoubleSide; ring.rotation.x = 1.25; g.add(ring); return { g, spin: 0.3 }; },
  star: (c) => { const s = new THREE.Shape(); for (let i = 0; i < 10; i++) { const a = (i / 10) * Math.PI * 2 + Math.PI / 2, rr = i % 2 ? 0.45 : 1; i ? s.lineTo(Math.cos(a) * rr, Math.sin(a) * rr) : s.moveTo(Math.cos(a) * rr, Math.sin(a) * rr); }
    const g = new THREE.Group(); g.add(mesh(new THREE.ExtrudeGeometry(s, { depth: 0.3, bevelEnabled: true, bevelSize: 0.05, bevelThickness: 0.05 }), std(c || "#ffd23f", { metalness: 0.4, emissive: col(c || "#ffd23f"), emissiveIntensity: 0.25 }))); g.children[0].position.z = -0.15; return { g, spin: 0.8 }; },
  rocket: (c, a) => { const g = new THREE.Group(); g.add(mesh(new THREE.CylinderGeometry(0.38, 0.42, 1.6, 24), std(c || "#f1f1f1")));
    g.add(mesh(new THREE.ConeGeometry(0.38, 0.7, 24), std(a || "#e63946"), 0, 1.15, 0));
    g.add(mesh(new THREE.SphereGeometry(0.16, 16, 12), std("#5ec8ff", { emissive: col("#2a9df4"), emissiveIntensity: 0.6 }), 0, 0.35, 0.36));
    for (let i = 0; i < 3; i++) { const f = mesh(new THREE.BoxGeometry(0.06, 0.55, 0.45), std(a || "#e63946")); const ang = (i / 3) * Math.PI * 2; f.position.set(Math.sin(ang) * 0.42, -0.65, Math.cos(ang) * 0.42); f.rotation.y = ang; g.add(f); }
    const flame = mesh(new THREE.ConeGeometry(0.28, 0.9, 16), glowMat("#ffb703", 0.9), 0, -1.3, 0); flame.rotation.x = Math.PI; g.add(flame); g.add(at(glowSprite("#ff7b00", 1.6, 0.8), 0, -1.4, 0));
    return { g, update: (t) => { flame.scale.set(1, 0.8 + 0.3 * Math.sin(t * 30), 1); g.position.y += Math.sin(t * 20) * 0.01; } }; },
  satellite: (c, a) => { const g = new THREE.Group(); g.add(mesh(new THREE.BoxGeometry(0.6, 0.6, 0.6), std(c || "#d4af37", { metalness: 0.7, roughness: 0.3 })));
    for (const s of [-1, 1]) g.add(mesh(new THREE.BoxGeometry(1.3, 0.5, 0.04), std(a || "#1d3557", { metalness: 0.5 }), s * 1.0, 0, 0));
    g.add(mesh(new THREE.ConeGeometry(0.25, 0.3, 20, 1, true), std("#eee"), 0, 0.45, 0)); return { g, spin: 0.4 }; },
  airplane: (c, a) => { const g = new THREE.Group(); const body = mesh(new THREE.CapsuleGeometry(0.22, 1.7, 8, 16), std(c || "#f8f9fa")); body.rotation.z = Math.PI / 2; g.add(body);
    g.add(mesh(new THREE.BoxGeometry(0.5, 0.05, 2.2), std(a || "#457b9d"), 0.05, 0, 0)); g.add(mesh(new THREE.BoxGeometry(0.3, 0.45, 0.05), std(a || "#457b9d"), -0.9, 0.25, 0));
    return { g, update: (t) => { g.rotation.z = Math.sin(t * 1.5) * 0.08; } }; },
  car: (c, a) => { const g = new THREE.Group(); g.add(mesh(new THREE.BoxGeometry(1.9, 0.45, 0.9), std(c || "#e63946", { metalness: 0.4, roughness: 0.3 }), 0, 0, 0));
    g.add(mesh(new THREE.BoxGeometry(1.0, 0.4, 0.8), std("#a8dadc", { metalness: 0.2, roughness: 0.1 }), -0.1, 0.4, 0));
    const wheels = []; for (const x of [-0.6, 0.6]) for (const z of [-0.45, 0.45]) { const w = mesh(new THREE.CylinderGeometry(0.22, 0.22, 0.15, 20), std("#222"), x, -0.25, z); w.rotation.x = Math.PI / 2; g.add(w); wheels.push(w); }
    return { g, update: (t) => wheels.forEach((w) => (w.rotation.y = -t * 8)) }; },
  phone: (c, a) => { const g = new THREE.Group(); g.add(mesh(new THREE.BoxGeometry(0.95, 1.9, 0.1), std(c || "#1d1d1f", { metalness: 0.6, roughness: 0.25 })));
    const scr = mesh(new THREE.PlaneGeometry(0.85, 1.75), glowMat(a || "#4cc9f0", 0.95), 0, 0, 0.056); g.add(scr);
    return { g, update: (t) => { scr.material.opacity = 0.75 + 0.2 * Math.sin(t * 4); g.rotation.y = Math.sin(t * 0.8) * 0.4; } }; },
  lightbulb: (c, a) => { const g = new THREE.Group(); const bulb = mesh(new THREE.SphereGeometry(0.7, 32, 24), std(c || "#fff3b0", { emissive: col(c || "#ffd166"), emissiveIntensity: 0.9, transparent: true, opacity: 0.95 }), 0, 0.3, 0); g.add(bulb);
    g.add(mesh(new THREE.CylinderGeometry(0.3, 0.3, 0.45, 20), std(a || "#adb5bd", { metalness: 0.8 }), 0, -0.55, 0)); const glow = glowSprite("#ffd166", 3, 0.7); glow.position.y = 0.3; g.add(glow);
    return { g, update: (t) => { glow.material.opacity = 0.55 + 0.3 * Math.sin(t * 5); } }; },
  brain: (c, a, r) => { const geo = new THREE.SphereGeometry(0.95, 64, 48); const p = geo.attributes.position;
    for (let i = 0; i < p.count; i++) { const v = new THREE.Vector3().fromBufferAttribute(p, i); const n = 1 + 0.07 * Math.sin(v.x * 14) * Math.sin(v.y * 12) * Math.sin(v.z * 13) - (Math.abs(v.x) < 0.05 ? 0.06 : 0); v.multiplyScalar(n); v.y *= 0.85; p.setXYZ(i, v.x, v.y, v.z); }
    geo.computeVertexNormals(); const g = new THREE.Group(); g.add(mesh(geo, std(c || "#f4a6b7", { roughness: 0.6 }))); g.add(glowSprite(a || "#ff8fab", 2.8, 0.25)); return { g, spin: 0.25 }; },
  heart: (c) => { const s = new THREE.Shape(); s.moveTo(0, -0.9); s.bezierCurveTo(-1.4, 0, -0.9, 1, 0, 0.45); s.bezierCurveTo(0.9, 1, 1.4, 0, 0, -0.9);
    const g = new THREE.Group(); const m = mesh(new THREE.ExtrudeGeometry(s, { depth: 0.45, bevelEnabled: true, bevelSize: 0.12, bevelThickness: 0.12, bevelSegments: 4 }), std(c || "#e63946", { roughness: 0.35 })); m.position.z = -0.22; g.add(m);
    return { g, update: (t) => { const b = 1 + 0.08 * Math.max(0, Math.sin(t * 7.5)); g.scale.multiplyScalar(b); } }; },
  cell: (c, a) => { const g = new THREE.Group(); g.add(mesh(new THREE.SphereGeometry(1, 40, 28), std(c || "#90e0ef", { transparent: true, opacity: 0.45, roughness: 0.2 })));
    g.add(mesh(new THREE.SphereGeometry(0.38, 28, 20), std(a || "#7209b7"), 0.15, 0.1, 0)); return { g, spin: 0.3 }; },
  virus: (c, a) => { const g = new THREE.Group(); g.add(mesh(new THREE.SphereGeometry(0.7, 32, 24), std(c || "#ef476f")));
    const d = new THREE.Vector3(); for (let i = 0; i < 26; i++) { const y = 1 - (i / 25) * 2, rr = Math.sqrt(1 - y * y), th = i * 2.4; d.set(Math.cos(th) * rr, y, Math.sin(th) * rr);
      const sp = mesh(new THREE.CylinderGeometry(0.03, 0.03, 0.35, 6), std(a || "#ffd166")); sp.position.copy(d.clone().multiplyScalar(0.85)); sp.lookAt(d.clone().multiplyScalar(2)); sp.rotateX(Math.PI / 2); g.add(sp);
      g.add(mesh(new THREE.SphereGeometry(0.07, 10, 8), std(a || "#ffd166"), d.x * 1.03, d.y * 1.03, d.z * 1.03)); }
    return { g, spin: 0.5 }; },
  drop: (c) => { const pts = []; for (let i = 0; i <= 20; i++) { const t = i / 20, a = t * Math.PI; pts.push(new THREE.Vector2(Math.sin(a) * 0.7 * Math.pow(Math.sin(a / 2), 0.6), -Math.cos(a) * 0.9 + 0.1)); }
    return { g: mesh(new THREE.LatheGeometry(pts, 32), std(c || "#4cc9f0", { roughness: 0.05, metalness: 0.1, transparent: true, opacity: 0.85 })), spin: 0.4 }; },
  mountain: (c, a) => { const g = new THREE.Group(); [[0, 1.8, 1.1], [-1.1, 1.2, 0.8], [1.0, 1.35, 0.85]].forEach(([x, h, r]) => { g.add(mesh(new THREE.ConeGeometry(r, h, 5), std(c || "#6c757d", { flatShading: true }), x, h / 2 - 0.9, 0)); g.add(mesh(new THREE.ConeGeometry(r * 0.38, h * 0.36, 5), std(a || "#ffffff", { flatShading: true }), x, h - 0.9 - h * 0.18, 0)); }); return { g }; },
  tree: (c) => { const g = new THREE.Group(); g.add(mesh(new THREE.CylinderGeometry(0.12, 0.16, 0.8, 10), std("#7f5539"), 0, -0.6, 0));
    [[0.9, 1.0, 0], [0.7, 0.85, 0.55], [0.5, 0.7, 1.0]].forEach(([r, h, y]) => g.add(mesh(new THREE.ConeGeometry(r, h, 10), std(c || "#2d6a4f", { flatShading: true }), 0, y, 0)));
    return { g, update: (t) => { g.rotation.z = Math.sin(t * 1.8) * 0.04; } }; },
  city: (c, a, r) => { const g = new THREE.Group(); for (let i = 0; i < 9; i++) { const h = 0.6 + r() * 2.2, w = 0.35 + r() * 0.3, x = -1.6 + i * 0.4;
      const b = mesh(new THREE.BoxGeometry(w, h, 0.5), std(c || "#22223b", { roughness: 0.7 }), x, h / 2 - 1.1, (r() - 0.5) * 0.6); g.add(b);
      for (let k = 0; k < Math.floor(h * 4); k++) if (r() > 0.4) g.add(mesh(new THREE.PlaneGeometry(0.07, 0.07), glowMat(a || "#ffd166", 0.9), x + (r() - 0.5) * w * 0.7, -1.0 + k * 0.25, b.position.z + 0.26)); }
    return { g }; },
  cloud: (c) => { const g = new THREE.Group(); [[0, 0, 0.6], [-0.6, -0.1, 0.45], [0.6, -0.1, 0.48], [0.25, 0.3, 0.42], [-0.3, 0.25, 0.4]].forEach(([x, y, s]) => g.add(mesh(new THREE.SphereGeometry(s, 20, 14), std(c || "#ffffff", { roughness: 1 }), x, y, 0)));
    return { g, update: (t) => { g.position.x += Math.sin(t * 0.5) * 0.15; } }; },
  lightning: (c) => { const s = new THREE.Shape(); s.moveTo(0.2, 1.2); s.lineTo(-0.45, 0.05); s.lineTo(0.05, 0.05); s.lineTo(-0.25, -1.2); s.lineTo(0.5, 0.25); s.lineTo(0.0, 0.25); s.lineTo(0.35, 1.2);
    const g = new THREE.Group(); const m = mesh(new THREE.ExtrudeGeometry(s, { depth: 0.15, bevelEnabled: false }), glowMat(c || "#ffe066")); g.add(m); g.add(glowSprite("#fff3b0", 3, 0.6));
    return { g, update: (t) => { const on = Math.sin(t * 9) > -0.2 ? 1 : 0.2; m.material.opacity = on; } }; },
  fire: (c) => { const g = new THREE.Group(); const fl = [];
    [["#ff4800", 0.7, 1.6], ["#ff9e00", 0.5, 1.2], ["#ffd60a", 0.3, 0.8]].forEach(([cc, r, h], i) => { const m = mesh(new THREE.ConeGeometry(r, h, 16), glowMat(i ? cc : c || cc, 0.9), 0, h / 2 - 0.8, i * 0.05); g.add(m); fl.push(m); });
    g.add(at(glowSprite("#ff7b00", 3.2, 0.6), 0, -0.1, 0));
    return { g, update: (t) => fl.forEach((m, i) => { m.scale.y = 1 + 0.18 * Math.sin(t * (11 + i * 4) + i); m.scale.x = 1 + 0.08 * Math.sin(t * (7 + i * 3)); }) }; },
  snowflake: (c) => { const g = new THREE.Group(); const m = std(c || "#e0f7ff", { emissive: col("#9ad7ff"), emissiveIntensity: 0.3 });
    for (let i = 0; i < 6; i++) { const arm = new THREE.Group(); arm.rotation.z = (i / 6) * Math.PI * 2; arm.add(mesh(new THREE.BoxGeometry(0.08, 1.8, 0.08), m, 0, 0.45, 0));
      for (const s of [-1, 1]) { const b = mesh(new THREE.BoxGeometry(0.06, 0.4, 0.06), m, s * 0.13, 0.95, 0); b.rotation.z = -s * 0.8; arm.add(b); } g.add(arm); }
    return { g, spin: 0.6 }; },
  magnet: (c, a) => { const g = new THREE.Group(); const u = mesh(new THREE.TorusGeometry(0.6, 0.22, 16, 32, Math.PI), std(c || "#e63946")); g.add(u);
    for (const s of [-1, 1]) g.add(mesh(new THREE.BoxGeometry(0.44, 0.5, 0.44), std(a || "#dee2e6", { metalness: 0.8 }), s * 0.6, -0.25, 0)); g.rotation.z = Math.PI; return { g, update: (t) => { g.position.y += Math.sin(t * 6) * 0.03; } }; },
  gear: (c) => { const g = new THREE.Group(); const m = mesh(new THREE.ExtrudeGeometry(gearShape(), { depth: 0.25, bevelEnabled: true, bevelSize: 0.03, bevelThickness: 0.03 }), std(c || "#adb5bd", { metalness: 0.8, roughness: 0.3 }));
    m.position.z = -0.12; g.add(m); return { g, update: (t) => { m.rotation.z = t * 1.2; } }; },
  coin: (c) => { const m = mesh(new THREE.CylinderGeometry(0.85, 0.85, 0.14, 40), std(c || "#ffcc33", { metalness: 0.9, roughness: 0.25 })); m.rotation.x = Math.PI / 2; const g = new THREE.Group(); g.add(m); return { g, spin: 2.2 }; },
  chart: (c, a) => { const g = new THREE.Group(); const bars = []; const hs = [0.6, 1.0, 0.8, 1.5, 2.1];
    hs.forEach((h, i) => { const b = mesh(new THREE.BoxGeometry(0.42, 1, 0.42), std(i === hs.length - 1 ? a || "#06d6a0" : c || "#118ab2"), -1.1 + i * 0.55, 0, 0); g.add(b); bars.push([b, h]); });
    return { g, update: (t) => bars.forEach(([b, h], i) => { const k = easeOut((t - 0.25 - i * 0.12) / 0.6); b.scale.y = Math.max(0.01, h * k); b.position.y = (h * k) / 2 - 1.0; }) }; },
  arrow: (c) => { const s = new THREE.Shape(); s.moveTo(-1, 0.18); s.lineTo(0.3, 0.18); s.lineTo(0.3, 0.5); s.lineTo(1, 0); s.lineTo(0.3, -0.5); s.lineTo(0.3, -0.18); s.lineTo(-1, -0.18);
    const g = new THREE.Group(); const m = mesh(new THREE.ExtrudeGeometry(s, { depth: 0.2, bevelEnabled: true, bevelSize: 0.03, bevelThickness: 0.03 }), std(c || "#06d6a0")); m.position.z = -0.1; g.add(m);
    return { g, update: (t) => { g.position.x += Math.sin(t * 4) * 0.12; } }; },
  clock: (c, a) => { const g = new THREE.Group(); const face = mesh(new THREE.CylinderGeometry(1, 1, 0.15, 48), std(c || "#f8f9fa")); face.rotation.x = Math.PI / 2; g.add(face);
    const rim = mesh(new THREE.TorusGeometry(1, 0.08, 12, 48), std(a || "#e63946", { metalness: 0.5 })); g.add(rim);
    const hh = new THREE.Group(), mh = new THREE.Group(); hh.add(mesh(new THREE.BoxGeometry(0.08, 0.5, 0.04), std("#222"), 0, 0.25, 0.1)); mh.add(mesh(new THREE.BoxGeometry(0.05, 0.8, 0.04), std("#222"), 0, 0.4, 0.12)); g.add(hh, mh);
    return { g, update: (t) => { mh.rotation.z = -t * 3; hh.rotation.z = -t * 0.25; } }; },
  crystal: (c) => { const g = new THREE.Group(); g.add(mesh(new THREE.OctahedronGeometry(0.9, 0), std(c || "#9b5de5", { flatShading: true, metalness: 0.2, roughness: 0.1, transparent: true, opacity: 0.9 }))); g.add(glowSprite(c || "#c77dff", 2.6, 0.4)); return { g, spin: 0.7 }; },
  battery: (c, a) => { const g = new THREE.Group(); g.add(mesh(new THREE.CylinderGeometry(0.45, 0.45, 1.6, 28), std("#343a40", { metalness: 0.5 })));
    g.add(mesh(new THREE.CylinderGeometry(0.15, 0.15, 0.15, 16), std("#ced4da", { metalness: 0.9 }), 0, 0.88, 0));
    const lvl = mesh(new THREE.CylinderGeometry(0.47, 0.47, 1, 28), std(c || "#06d6a0", { emissive: col(c || "#06d6a0"), emissiveIntensity: 0.4 }), 0, 0, 0); g.add(lvl);
    return { g, update: (t) => { const k = 0.2 + 0.8 * ((t * 0.35) % 1); lvl.scale.y = k * 1.5; lvl.position.y = -0.75 + (k * 1.5) / 2; } }; },
  chip: (c, a) => { const g = new THREE.Group(); g.add(mesh(new THREE.BoxGeometry(1.4, 1.4, 0.18), std(c || "#2b2d42", { metalness: 0.4 })));
    g.add(mesh(new THREE.BoxGeometry(0.7, 0.7, 0.05), std("#8d99ae", { metalness: 0.9 }), 0, 0, 0.11));
    for (let i = 0; i < 6; i++) for (const s of [-1, 1]) { g.add(mesh(new THREE.BoxGeometry(0.06, 0.3, 0.04), std(a || "#ffd166", { metalness: 0.9 }), -0.55 + i * 0.22, s * 0.85, 0)); g.add(mesh(new THREE.BoxGeometry(0.3, 0.06, 0.04), std(a || "#ffd166", { metalness: 0.9 }), s * 0.85, -0.55 + i * 0.22, 0)); }
    return { g, update: (t) => { g.rotation.x = -0.5 + Math.sin(t) * 0.1; g.rotation.y = Math.sin(t * 0.7) * 0.3; } }; },
  magnifier: (c, a) => { const g = new THREE.Group(); g.add(mesh(new THREE.TorusGeometry(0.6, 0.1, 16, 40), std(c || "#343a40", { metalness: 0.6 })));
    g.add(mesh(new THREE.CircleGeometry(0.55, 32), std("#bde0fe", { transparent: true, opacity: 0.35, roughness: 0.05 })));
    const h = mesh(new THREE.CylinderGeometry(0.09, 0.11, 0.9, 12), std(a || "#7f5539"), 0.7, -0.7, 0); h.rotation.z = Math.PI / 4; g.add(h);
    return { g, update: (t) => { g.position.x += Math.sin(t * 1.3) * 0.25; g.position.y += Math.cos(t * 1.1) * 0.15; } }; },
  cube: (c) => ({ g: mesh(new THREE.BoxGeometry(1.2, 1.2, 1.2), std(c || "#4361ee", { roughness: 0.3 })), spin: 0.6 }),
  sphere: (c) => ({ g: mesh(new THREE.SphereGeometry(0.85, 40, 28), std(c || "#f72585", { roughness: 0.2, metalness: 0.3 })) }),
  ring: (c) => ({ g: mesh(new THREE.TorusGeometry(0.8, 0.22, 24, 64), std(c || "#4cc9f0", { metalness: 0.6, roughness: 0.2 })), spin: 0.8 }),
  pyramid: (c) => ({ g: mesh(new THREE.ConeGeometry(1.0, 1.4, 4), std(c || "#e9c46a", { flatShading: true })), spin: 0.4 }),
};
export const OBJECT_NAMES = [...Object.keys(OBJECTS), "label", "character"];

// ── cartoon presenter character ──────────────────────────────
function character(spec, rnd) {
  const skin = spec.skin || "#f1c27d", outfit = spec.outfit || spec.color || "#4361ee", pants = spec.pants || "#2b2d42";
  const root = new THREE.Group(), body = new THREE.Group(); root.add(body);
  const torso = mesh(new THREE.CapsuleGeometry(0.42, 0.55, 8, 20), std(outfit), 0, 0.15, 0); body.add(torso);
  const head = new THREE.Group(); head.position.set(0, 1.05, 0); body.add(head);
  head.add(mesh(new THREE.SphereGeometry(0.48, 32, 24), std(skin, { roughness: 0.6 })));
  head.add(mesh(new THREE.SphereGeometry(0.5, 32, 16, 0, Math.PI * 2, 0, Math.PI / 2.3), std(spec.hair || "#3d2c1e", { roughness: 0.8 }), 0, 0.04, -0.02));
  const eyes = [];
  for (const s of [-1, 1]) { const e = new THREE.Group(); e.position.set(s * 0.17, 0.05, 0.42); e.add(mesh(new THREE.SphereGeometry(0.1, 16, 12), std("#ffffff")));
    e.add(mesh(new THREE.SphereGeometry(0.05, 12, 10), std("#1b1b1b"), 0, 0, 0.07)); head.add(e); eyes.push(e); }
  const mouth = mesh(new THREE.TorusGeometry(0.11, 0.03, 8, 16, Math.PI), std("#7a2e2e"), 0, -0.17, 0.44); mouth.rotation.z = Math.PI; head.add(mouth);
  const arms = [], legs = [];
  for (const s of [-1, 1]) {
    const sh = new THREE.Group(); sh.position.set(s * 0.52, 0.5, 0); body.add(sh);
    sh.add(mesh(new THREE.CapsuleGeometry(0.13, 0.55, 6, 12), std(outfit), 0, -0.36, 0));
    sh.add(mesh(new THREE.SphereGeometry(0.14, 14, 10), std(skin), 0, -0.75, 0)); arms.push(sh);
    const hip = new THREE.Group(); hip.position.set(s * 0.2, -0.45, 0); body.add(hip);
    hip.add(mesh(new THREE.CapsuleGeometry(0.15, 0.55, 6, 12), std(pants), 0, -0.38, 0));
    hip.add(mesh(new THREE.BoxGeometry(0.26, 0.14, 0.38), std("#212529"), 0, -0.78, 0.06)); legs.push(hip);
  }
  root.scale.setScalar(1.25);
  const action = spec.action || "explain";
  const update = (t) => {
    const L = arms[0], R = arms[1];
    body.position.set(0, 0, 0); body.rotation.set(0, 0, 0); head.rotation.set(0, 0, 0);
    [L, R].forEach((a) => a.rotation.set(0, 0, 0)); legs.forEach((l) => l.rotation.set(0, 0, 0));
    body.scale.set(1, 1 + 0.015 * Math.sin(t * 3), 1);
    const blink = (t % 3.1) < 0.12 ? 0.1 : 1; eyes.forEach((e) => (e.scale.y = blink));
    mouth.scale.set(1, 0.6 + 0.5 * Math.abs(Math.sin(t * 9)), 1);
    switch (action) {
      case "wave": R.rotation.z = 2.6 + Math.sin(t * 8) * 0.35; L.rotation.z = -0.15; head.rotation.z = Math.sin(t * 2) * 0.08; break;
      case "walk": { const p = t * 6; legs[0].rotation.x = Math.sin(p) * 0.6; legs[1].rotation.x = -Math.sin(p) * 0.6;
        L.rotation.x = -Math.sin(p) * 0.5; R.rotation.x = Math.sin(p) * 0.5; body.position.y = Math.abs(Math.sin(p)) * 0.08; root.rotation.y = 0.5; break; }
      case "point": R.rotation.z = 1.45; R.rotation.y = 0.2; L.rotation.z = -0.2; body.rotation.z = -0.05; head.rotation.y = 0.35; break;
      case "jump": { const h = Math.abs(Math.sin(t * 4)); body.position.y = h * 0.6; L.rotation.z = -2.4 * h; R.rotation.z = 2.4 * h;
        legs[0].rotation.x = -0.4 * h; legs[1].rotation.x = -0.4 * h; break; }
      case "think": R.rotation.z = 2.3; R.rotation.x = -0.9; L.rotation.z = -0.25; head.rotation.z = 0.18 + Math.sin(t * 1.5) * 0.06; head.rotation.x = -0.1; eyes.forEach((e) => (e.children[1].position.y = 0.04)); break;
      case "surprised": { const k = easeBack(t / 0.5); L.rotation.z = -2.7 * k; R.rotation.z = 2.7 * k; eyes.forEach((e) => e.scale.set(1.3, 1.3 * blink, 1.3));
        mouth.scale.set(1.2, 1.6, 1); body.position.y = Math.max(0, Math.sin(Math.min(t, 0.6) * 5.2)) * 0.3; break; }
      case "idle": L.rotation.z = -0.12; R.rotation.z = 0.12; head.rotation.y = Math.sin(t * 0.8) * 0.2; break;
      case "explain": default: L.rotation.z = -0.5 - 0.35 * Math.sin(t * 2.6); L.rotation.x = -0.6; R.rotation.z = 0.5 + 0.35 * Math.sin(t * 2.6 + 1.6); R.rotation.x = -0.6;
        head.rotation.z = Math.sin(t * 1.7) * 0.07; break;
    }
  };
  return { g: root, update };
}

// ── background scenery per world (far back, softened by fog) ──
function decor(scene, worldName, rnd) {
  const put = (type, n, opts) => {
    for (let i = 0; i < n; i++) {
      const o = (OBJECTS[type])(opts.color, opts.accent, rnd);
      const x = lerp(-opts.spread, opts.spread, n === 1 ? 0.5 : i / (n - 1)) + (rnd() - 0.5) * opts.jitter;
      const s = lerp(opts.s0, opts.s1, rnd());
      o.g.position.set(x, opts.y + (opts.yj ? (rnd() - 0.5) * opts.yj : 0), lerp(opts.z0, opts.z1, rnd()));
      o.g.scale.setScalar(s); o.g.rotation.y = (rnd() - 0.5) * 0.8; scene.add(o.g);
    }
  };
  switch (worldName) {
    case "night_city": put("city", 5, { spread: 11, jitter: 1.5, y: -2.6, z0: -12, z1: -16, s0: 2.2, s1: 3.2 }); break;
    case "forest":     put("tree", 9, { spread: 12, jitter: 1.2, y: -2.0, z0: -7, z1: -14, s0: 1.4, s1: 2.4 }); break;
    case "snow":       put("mountain", 4, { spread: 10, jitter: 2, y: -2.6, z0: -12, z1: -16, s0: 2.6, s1: 3.6, color: "#c9d6e8" }); break;
    case "desert":     put("pyramid", 2, { spread: 7, jitter: 2, y: -1.4, z0: -12, z1: -15, s0: 1.8, s1: 2.6, color: "#d9a066" }); break;
    case "sky_day":    put("cloud", 4, { spread: 9, jitter: 2, y: 4.5, yj: 2, z0: -9, z1: -13, s0: 1.2, s1: 2 }); break;
    case "sunset":     put("mountain", 3, { spread: 9, jitter: 2, y: -2.6, z0: -13, z1: -16, s0: 2.4, s1: 3.4, color: "#3d1f4f" }); break;
    case "ocean":      put("cloud", 3, { spread: 9, jitter: 2, y: 5.5, yj: 1.5, z0: -10, z1: -14, s0: 1.2, s1: 1.8 }); break;
    case "space":      put("planet", 1, { spread: 0, jitter: 10, y: 6, yj: 2, z0: -18, z1: -22, s0: 1.6, s1: 2.4, color: "#b5838d", accent: "#ffcdb2" }); break;
  }
  return () => {};
}

// ── animation wrapper for any object ─────────────────────────

// ── custom models: the script writer designs topic-specific objects from simple parts ──
const DEG = Math.PI / 180;
const num = (v, d) => (Number.isFinite(+v) ? +v : d);
const vec3 = (a, d = [0, 0, 0]) => [0, 1, 2].map((k) => num((a || [])[k], d[k]));

function partGeometry(p) {
  const sz = p.size || [], a = Math.max(1, Math.min(360, num(p.arc, 360))) * DEG;
  switch (p.shape) {
    case "box": return new THREE.BoxGeometry(num(sz[0], 1), num(sz[1], 1), num(sz[2], 1));
    case "cylinder": return new THREE.CylinderGeometry(num(sz[0], 0.5), num(sz[1], num(sz[0], 0.5)), num(sz[2], 1), 40, 1, !!p.open, 0, a);
    case "cone": return new THREE.ConeGeometry(num(sz[0], 0.5), num(sz[1], 1), 32, 1, !!p.open, 0, a);
    case "sphere": return new THREE.SphereGeometry(num(sz[0], 0.5), 40, 24, 0, a);
    case "hemisphere": return new THREE.SphereGeometry(num(sz[0], 0.5), 40, 16, 0, a, 0, Math.PI / 2);
    case "torus": return new THREE.TorusGeometry(num(sz[0], 1), num(sz[1], 0.15), 16, 64, a);
    case "ring": return new THREE.RingGeometry(num(sz[0], 0.5), num(sz[1], 1), 64, 1, 0, a);
    case "plane": return new THREE.PlaneGeometry(num(sz[0], 1), num(sz[1], 1));
    case "capsule": return new THREE.CapsuleGeometry(num(sz[0], 0.3), num(sz[1], 1), 8, 16);
    default: return null;
  }
}

function partMaterial(p) {
  const c = p.color || "#cccccc";
  const o = { roughness: num(p.rough, 0.5), metalness: num(p.metal, 0.05), side: THREE.DoubleSide };
  if (p.opacity != null && +p.opacity < 1) Object.assign(o, { transparent: true, opacity: Math.max(0.05, +p.opacity), depthWrite: false });
  if (p.emissive) Object.assign(o, { emissive: col(typeof p.emissive === "string" ? p.emissive : c), emissiveIntensity: 0.9 });
  if (p.shape === "plane" || p.shape === "ring") o.roughness = num(p.rough, 0.8);
  return std(c, o);
}

function arrayOffsets(arr) {   // repeat a part in a circle (seats round a stadium) or in a line (rows)
  if (!arr) return [{ p: [0, 0, 0], ry: 0 }];
  const n = Math.max(1, Math.min(120, Math.round(num(arr.count, 1)))), out = [];
  if (arr.radius != null) {
    const R = num(arr.radius, 1), sweep = Math.max(1, Math.min(360, num(arr.arc, 360))) * DEG, sy = num(arr.squash, 1);
    for (let i = 0; i < n; i++) {
      const ang = sweep >= 2 * Math.PI - 1e-3 ? (i / n) * sweep : (n === 1 ? 0 : (i / (n - 1)) * sweep) - sweep / 2;
      out.push({ p: [Math.sin(ang) * R, 0, Math.cos(ang) * R * sy], ry: arr.face_center === false ? 0 : ang });
    }
  } else {
    const st = vec3(arr.step, [0.3, 0, 0]);
    for (let i = 0; i < n; i++) out.push({ p: [st[0] * (i - (n - 1) / 2), st[1] * (i - (n - 1) / 2), st[2] * (i - (n - 1) / 2)], ry: 0 });
  }
  return out;
}

function flowPart(p, rnd) {   // particles streaming along a curve from → to (airflow, water, heat, signals…)
  const from = new THREE.Vector3(...vec3(p.from)), to = new THREE.Vector3(...vec3(p.to, [1, 0, 0]));
  const mid = from.clone().lerp(to, 0.5); mid.y += num(p.curve, 0.6);
  const curve = new THREE.QuadraticBezierCurve3(from, mid, to);
  const n = Math.max(4, Math.min(80, Math.round(num(p.count, 24)))), speed = num(p.speed, 0.6), sz = num((p.size || [])[0], 0.07);
  const g = new THREE.Group(), dots = [], c = p.color || "#7fd8ff";
  const geo = new THREE.SphereGeometry(sz, 10, 8), mat = glowMat(c, 0.95);
  for (let i = 0; i < n; i++) {
    const m = new THREE.Mesh(geo, mat); g.add(m);
    dots.push({ m, off: i / n, jitter: [(rnd() - 0.5) * 0.25, (rnd() - 0.5) * 0.25, (rnd() - 0.5) * 0.25] });
  }
  if (p.trail !== false) {   // faint guide line so the path reads even in a still frame
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(32)),
      new THREE.LineBasicMaterial({ color: col(c), transparent: true, opacity: 0.35 }));
    g.add(line);
  }
  const update = (t) => {
    for (const d of dots) {
      const k = (d.off + t * speed) % 1, pt = curve.getPoint(k);
      d.m.position.set(pt.x + d.jitter[0], pt.y + d.jitter[1], pt.z + d.jitter[2]);
      d.m.scale.setScalar(Math.sin(k * Math.PI) * 0.8 + 0.2);
    }
  };
  return { g, update };
}

function buildModel(def, rnd) {
  const g = new THREE.Group(), inner = new THREE.Group(); g.add(inner);
  const ups = [];
  const geoCache = new Map();
  for (const p of (def && def.parts) || []) {
    if (p.shape === "flow") { const f = flowPart(p, rnd); inner.add(f.g); ups.push(f.update); continue; }
    if (p.shape === "glow") { const s = glowSprite(p.color || "#ffffff", num((p.size || [])[0], 1), num(p.opacity, 0.7)); s.position.set(...vec3(p.pos)); inner.add(s); continue; }
    const key = JSON.stringify([p.shape, p.size, p.arc, p.open]);
    if (!geoCache.has(key)) geoCache.set(key, partGeometry(p));
    const geo = geoCache.get(key); if (!geo) continue;
    const mat = partMaterial(p), pos = vec3(p.pos), rot = vec3(p.rot).map((v) => v * DEG);
    for (const o of arrayOffsets(p.array)) {
      const holder = new THREE.Group(); holder.position.set(pos[0] + o.p[0], pos[1] + o.p[1], pos[2] + o.p[2]); holder.rotation.y = o.ry;
      const m = new THREE.Mesh(geo, mat); m.rotation.set(rot[0], rot[1], rot[2]); holder.add(m); inner.add(holder);
      if (p.scale) { const sc = vec3(p.scale, [1, 1, 1]); m.scale.set(sc[0], sc[1], sc[2]); }
      if (p.anim === "spin") ups.push((t) => { m.rotation.y = rot[1] + t * num(p.speed, 1.5); });
      if (p.anim === "spin_x") ups.push((t) => { m.rotation.x = rot[0] + t * num(p.speed, 1.5); });
      if (p.anim === "bob") ups.push((t) => { m.position.y = Math.sin(t * 2.5 + o.ry * 3) * 0.08; });
      if (p.anim === "pulse") { const b = m.scale.clone(); ups.push((t) => { m.scale.copy(b).multiplyScalar(1 + 0.08 * Math.sin(t * 5)); }); }
    }
    if (p.anim === "glow" || p.anim === "blink") {
      mat.emissive = col(typeof p.emissive === "string" ? p.emissive : p.color || "#ffffff");
      ups.push((t) => { mat.emissiveIntensity = p.anim === "blink" ? (Math.sin(t * 6) > 0 ? 1.2 : 0.1) : 0.5 + 0.5 * Math.sin(t * 3); });
    }
  }
  // auto-fit: centre the model and scale its biggest side to ~2.4 units, like the built-in objects
  const box = new THREE.Box3().setFromObject(inner), size = box.getSize(new THREE.Vector3()), c = box.getCenter(new THREE.Vector3());
  const k = 2.4 / Math.max(0.001, size.x, size.y, size.z);
  inner.position.set(-c.x * k, -c.y * k, -c.z * k); inner.scale.setScalar(k);
  return { g, spin: num(def && def.spin, 0), update: (t) => { for (const u of ups) u(t); } };
}

function placeAnimated(obj, spec, i, D) {
  const holder = new THREE.Group(); holder.add(obj.g);
  // x/y are screen-relative (-1 = left/bottom edge area, 1 = right/top); visible half-width ≈ 3.3 units at z=0
  const X = Math.max(-1, Math.min(1, +spec.x || 0)) * 2.6, Y = Math.max(-1, Math.min(1, spec.y == null ? 0.15 : +spec.y)) * 3.4 + 0.5;
  const Z = Math.max(-1, Math.min(1, +spec.z || 0)) * 1.5, S = Math.max(0.3, Math.min(2.2, +spec.scale || 1)) * 1.3;
  const delay = 0.12 + i * 0.18, anim = spec.anim || "pop_in";
  return { holder, update: (t) => {
    let x = X, y = Y, z = Z, s = S, ry = 0, rz = 0;
    const local = t - delay;
    switch (anim) {
      case "fly_in_left": x = lerp(-6, X, easeOut(local / 0.9)); break;
      case "fly_in_right": x = lerp(6, X, easeOut(local / 0.9)); break;
      case "drop_in": y = lerp(Y + 6, Y, easeBack(local / 0.8)); break;
      case "grow": s = S * easeOut(t / (D * 0.5)); break;
      case "orbit": { const a = t * 0.9 + i; x = X + Math.cos(a) * 1.3; z = Z + Math.sin(a) * 1.3; break; }
      case "none": break;
      default: s = S * easeBack(local / 0.55);
    }
    if (anim === "spin" || obj.spin) ry = t * (anim === "spin" ? 1.4 : obj.spin);
    if (anim === "wobble") rz = Math.sin(t * 3) * 0.25;
    if (anim === "bob" || anim === "float" || anim === "spin" || anim === "pop_in") y += Math.sin(t * 2.2 + i) * 0.12;
    if (anim === "pulse") s *= 1 + 0.08 * Math.sin(t * 5);
    holder.position.set(x, y, z); holder.scale.setScalar(Math.max(0.0001, s));
    obj.g.position.set(0, 0, 0); obj.g.scale.setScalar(1); obj.g.rotation.y = ry + num(spec.turn, 0) * DEG; obj.g.rotation.z = rz;
    holder.rotation.x = num(spec.tilt, 0) * DEG;
    if (obj.update) obj.update(t);
  } };
}

// ── public entry ─────────────────────────────────────────────
export function buildScene(canvas, opts) {
  const spec = opts.spec || {};
  if (spec.preset && TEMPLATE_NAMES.includes(spec.preset)) {
    return buildPreset(canvas, { width: opts.width, height: opts.height, duration: opts.duration, template: spec.preset,
      seed: opts.seed, params: { color: spec.color || "#3a7bd5", accent: spec.accent || "#ffb347" } });
  }
  const { width, height, duration: D } = opts;
  const rnd = rng(opts.seed || 7);
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(1); renderer.setSize(width, height, false);
  renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.ACESFilmicToneMapping;
  const scene = new THREE.Scene();
  const world = WORLDS[spec.world] || WORLDS.abstract;
  const top = spec.sky_top || world.top, bottom = spec.sky_bottom || world.bottom;
  scene.background = gradientBackground(top, bottom);
  { // reflection map from the world's own colours, so metal looks shiny instead of black
    const env = new THREE.Scene();
    env.add(new THREE.Mesh(new THREE.SphereGeometry(10, 32, 16), new THREE.MeshBasicMaterial({ map: gradientBackground(top, bottom), side: THREE.BackSide })));
    for (const [x, y, z, w, h] of [[4, 5, 3, 6, 3], [-6, 2, -2, 3, 5], [0, -6, 4, 8, 2]]) {
      const p = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide }));
      p.position.set(x, y, z); p.lookAt(0, 0, 0); env.add(p);
    }
    const pm = new THREE.PMREMGenerator(renderer); scene.environment = pm.fromScene(env, 0.04).texture; pm.dispose();
    scene.environmentIntensity = 0.55;
  }
  scene.fog = new THREE.Fog(new THREE.Color(bottom).lerp(new THREE.Color(top), 0.4), 14, 40);
  const aspect = width / height;
  const vfov = aspect < 1 ? (2 * Math.atan(Math.tan((44 * Math.PI) / 360) / aspect) * 180) / Math.PI : 44;
  const camera = new THREE.PerspectiveCamera(vfov, aspect, 0.1, 200);
  if (aspect < 1) camera.setViewOffset(width, height, 0, Math.round(height * 0.12), width, height);

  scene.add(new THREE.HemisphereLight(new THREE.Color(top).lerp(new THREE.Color("#ffffff"), 0.6), new THREE.Color(bottom), 1.3));
  const key = new THREE.DirectionalLight(0xfff1dd, 2.2); key.position.set(4, 6, 6); scene.add(key);
  const rim = new THREE.DirectionalLight(new THREE.Color(top).lerp(new THREE.Color("#9ad7ff"), 0.5), 1.4); rim.position.set(-5, 3, -4); scene.add(rim);

  const updaters = [];
  updaters.push(particles(scene, spec.particles || world.particles, rnd));
  const terrain = new THREE.Group(); scene.add(terrain);   // ground + scenery, moved up to meet a model's base
  updaters.push(ground(terrain, spec.ground || world.ground, { top, bottom }));
  if (!spec.sky_top && spec.ground !== "none") decor(terrain, spec.world, rnd);
  let standOn = null;
  const objs = (spec.objects || []).slice(0, 4);
  if (spec.character) objs.push({ type: "character", ...spec.character });
  scene.add(camera);
  objs.forEach((o, i) => {
    if (o.type === "label") { // pinned to the camera: always just under the title, whatever the camera does
      const lab = labelPlane(o.text || o.label, o.color, o.accent);
      const holder = new THREE.Group(); holder.add(lab); camera.add(holder);
      const halfH = 4.5 * Math.tan((vfov * Math.PI) / 360), off = aspect < 1 ? 0.24 : 0;
      const y = -off * halfH + 0.5 * halfH, s = Math.min(0.85, (halfH * aspect * 1.7) / 3.4), delay = 0.15 + i * 0.18;
      updaters.push((t) => {
        const k = easeBack((t - delay) / 0.5);
        holder.position.set(0, y + Math.sin(t * 2) * 0.04, -4.5); holder.scale.setScalar(Math.max(0.0001, s * k));
      });
      return;
    }
    let built;
    if (o.type === "character") built = character(o, rnd);
    else if (o.type === "label") built = { g: labelPlane(o.text || o.label, o.color, o.accent) };
    else if (o.type === "model" && o.def) built = buildModel(o.def, rnd);
    else built = (OBJECTS[o.type] || OBJECTS.crystal)(o.color, o.accent, rnd);
    const placed = placeAnimated(built, o, i, D);
    scene.add(placed.holder); updaters.push(placed.update);
    if (o.type === "model" && Math.abs(num(o.tilt, 0)) < 25 && !standOn) standOn = placed;
  });
  if (standOn) {   // side view of a model: the ground meets its base so it stands instead of floating
    standOn.update(D); standOn.holder.updateMatrixWorld(true);
    const minY = new THREE.Box3().setFromObject(standOn.holder).min.y;
    terrain.position.y = minY + 2.6 - 0.02;
  }
  updaters.push(cameraMove(camera, spec.camera || "dolly_in", D, rnd));
  return (t) => { for (const u of updaters) u(t); renderer.render(scene, camera); };
}

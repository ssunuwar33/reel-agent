// kit2d.js — small animation helpers for 2D explainer scenes (SVG + GSAP), used by the 2D director.
// Every helper adds to the scene's paused timeline `tl` at a time in SECONDS (scene time), so actions land
// exactly on the spoken word. Coordinates are the 1080x1920 SVG canvas.
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const $ = (s) => (typeof s === "string" ? document.querySelector(s) : s);
  const svg = () => document.querySelector("#stage");
  const layer = () => document.querySelector("#fx") || svg();
  const el = (tag, attrs, parent) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    (parent || layer()).appendChild(e);
    return e;
  };
  const K = {};
  K.tl = null;
  K.at = (t) => Math.max(0, Number(t) || 0);

  // ── entrances / exits ─────────────────────────────────────
  K.pop = (s, t, d = 0.35) => K.tl.fromTo($(s), { scale: 0, opacity: 0, transformOrigin: "50% 50%" },
    { scale: 1, opacity: 1, duration: d, ease: "back.out(2)", immediateRender: true }, K.at(t));
  K.fadeIn = (s, t, d = 0.4) => K.tl.fromTo($(s), { opacity: 0 }, { opacity: 1, duration: d, immediateRender: true }, K.at(t));
  K.fadeOut = (s, t, d = 0.4) => K.tl.to($(s), { opacity: 0, duration: d }, K.at(t));
  K.slideIn = (s, t, from = "left", d = 0.5) => {
    const v = { left: { x: -900 }, right: { x: 900 }, up: { y: -900 }, down: { y: 900 } }[from] || { x: -900 };
    return K.tl.fromTo($(s), { ...v, opacity: 0 }, { x: 0, y: 0, opacity: 1, duration: d, ease: "power3.out",
      immediateRender: true }, K.at(t));
  };
  K.drop = (s, t, h = 700, d = 0.7) => K.tl.fromTo($(s), { y: -h, opacity: 1 },
    { y: 0, duration: d, ease: "bounce.out", immediateRender: true }, K.at(t));
  // ── motion ────────────────────────────────────────────────
  K.move = (s, t, dx, dy, d = 0.6, ease = "power2.inOut") => K.tl.to($(s), { x: `+=${dx}`, y: `+=${dy}`, duration: d, ease }, K.at(t));
  K.moveTo = (s, t, x, y, d = 0.6, ease = "power2.inOut") => K.tl.to($(s), { x, y, duration: d, ease }, K.at(t));
  K.turn = (s, t, deg, d = 0.5, origin = "50% 50%") => K.tl.to($(s), { rotation: `+=${deg}`, transformOrigin: origin, duration: d,
    ease: "power2.inOut" }, K.at(t));
  K.spin = (s, t0, t1, turns = 3, origin = "50% 50%") => K.tl.to($(s), { rotation: `+=${360 * turns}`, transformOrigin: origin,
    duration: Math.max(0.1, t1 - t0), ease: "none" }, K.at(t0));
  K.shake = (s, t, d = 0.4, px = 14) => K.tl.fromTo($(s), { x: -px }, { x: px, duration: 0.05, repeat: Math.round(d / 0.05),
    yoyo: true, ease: "none", clearProps: "x" }, K.at(t));
  K.pulse = (s, t, times = 2, k = 1.12) => K.tl.to($(s), { scale: k, transformOrigin: "50% 50%", duration: 0.18,
    repeat: times * 2 - 1, yoyo: true, ease: "sine.inOut" }, K.at(t));
  K.squash = (s, t) => K.tl.to($(s), { scaleY: 0.82, scaleX: 1.12, transformOrigin: "50% 100%", duration: 0.09,
    repeat: 1, yoyo: true }, K.at(t));
  // grow from one edge: a level rising, ice growing down, a bar filling. dir: up | down | right | left
  K.grow = (s, t0, t1, dir = "up", from = 0) => {
    const o = { up: "50% 100%", down: "50% 0%", right: "0% 50%", left: "100% 50%" }[dir];
    const prop = dir === "up" || dir === "down" ? "scaleY" : "scaleX";
    return K.tl.fromTo($(s), { [prop]: from, transformOrigin: o }, { [prop]: 1, duration: Math.max(0.1, t1 - t0),
      ease: "power1.inOut", immediateRender: true }, K.at(t0));
  };
  K.color = (s, t, fill, d = 0.5) => K.tl.to($(s), { fill, duration: d }, K.at(t));
  K.draw = (s, t, d = 0.8) => {           // a line/path draws itself
    const p = $(s); const L = p.getTotalLength ? p.getTotalLength() : 1000;
    p.style.strokeDasharray = L;
    return K.tl.fromTo(p, { strokeDashoffset: L }, { strokeDashoffset: 0, duration: d, ease: "power1.inOut",
      immediateRender: true }, K.at(t));
  };
  // ── camera: zoom the whole picture (#cam group) to a point, for a close-up on the beat ──
  // the point (cx, cy) ends up in the middle of the safe zone (540, 880), k times bigger
  K.zoom = (t, k, cx = 540, cy = 880, d = 0.7) => K.tl.to("#cam", { scale: k, x: (540 - cx * k), y: (880 - cy * k),
    svgOrigin: "0 0", duration: d, ease: "power2.inOut" }, K.at(t));

  // ── effects for invisible things ──────────────────────────
  // dots flowing along a path (air, water, heat, electricity, cars, blood…)
  K.flow = (pathSel, t0, t1, { n = 8, r = 12, color = "#ffffff", stroke = "#23303b", speed = 1.2 } = {}) => {
    const p = $(pathSel); if (!p) return;
    const L = p.getTotalLength();
    for (let i = 0; i < n; i++) {
      const c = el("circle", { r, fill: color, stroke, "stroke-width": 3, opacity: 0 });
      const o = { u: 0 };
      const dur = Math.max(0.3, (t1 - t0) / speed);
      const start = t0 + (i / n) * dur;
      K.tl.set(c, { opacity: 1 }, K.at(start));
      K.tl.to(o, { u: 1, duration: dur, ease: "none", repeat: Math.max(0, Math.floor((t1 - start) / dur)),
        onUpdate: () => { const q = p.getPointAtLength(o.u * L); c.setAttribute("cx", q.x); c.setAttribute("cy", q.y); } },
        K.at(start));
      K.tl.set(c, { opacity: 0 }, K.at(t1));
    }
  };
  // bubbles rising inside a box (air in water, fizz)
  K.bubbles = (t0, t1, { x = 400, y = 1200, w = 280, h = 300, n = 14, r = 10, color = "#ffffff" } = {}) => {
    for (let i = 0; i < n; i++) {
      const bx = x + ((i * 97) % w), rr = r * (0.6 + ((i * 37) % 10) / 12);
      const c = el("circle", { cx: bx, cy: y + h, r: rr, fill: color, stroke: "#23303b", "stroke-width": 2.5, opacity: 0 });
      const s = t0 + ((i * 0.37) % Math.max(0.2, t1 - t0 - 0.5));
      K.tl.fromTo(c, { opacity: 0, y: 0 }, { opacity: 1, y: -h * (0.7 + ((i * 13) % 10) / 30), duration: 1.1,
        ease: "power1.in", immediateRender: false }, K.at(s));
      K.tl.to(c, { opacity: 0, duration: 0.2 }, K.at(s + 1.0));
    }
  };
  // wavy lines drifting (cold = "#7cc8ff", heat = "#ff8a3d", smell, sound)
  K.waves = (t0, t1, { x = 540, y = 900, n = 3, color = "#7cc8ff", dir = "up", len = 160 } = {}) => {
    for (let i = 0; i < n; i++) {
      const xx = x + (i - (n - 1) / 2) * 70;
      const p = el("path", { d: `M${xx} ${y} q 30 -${len / 4} 0 -${len / 2} q -30 -${len / 4} 0 -${len / 2}`,
        fill: "none", stroke: color, "stroke-width": 18, "stroke-linecap": "round", opacity: 0 });
      if (dir === "left" || dir === "right") p.setAttribute("transform", `rotate(90 ${xx} ${y - len / 2})`);
      const dy = dir === "up" ? -120 : dir === "down" ? 120 : 0, dx = dir === "left" ? -120 : dir === "right" ? 120 : 0;
      K.tl.fromTo(p, { opacity: 0, x: 0, y: 0 }, { opacity: 1, x: dx, y: dy, duration: Math.max(0.4, t1 - t0),
        ease: "sine.inOut", repeat: 0, immediateRender: false }, K.at(t0 + i * 0.15));
      K.tl.to(p, { opacity: 0, duration: 0.25 }, K.at(t1));
    }
  };
  K.sparkle = (t, { x = 540, y = 900, n = 8, color = "#ffd84a", size = 120 } = {}) => {
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2;
      const l = el("line", { x1: x, y1: y, x2: x, y2: y, stroke: color, "stroke-width": 10, "stroke-linecap": "round", opacity: 0 });
      K.tl.fromTo(l, { attr: { x2: x, y2: y }, opacity: 1 }, { attr: { x2: x + Math.cos(a) * size, y2: y + Math.sin(a) * size },
        duration: 0.3, ease: "power2.out", immediateRender: false }, K.at(t));
      K.tl.to(l, { opacity: 0, duration: 0.25 }, K.at(t + 0.3));
    }
  };
  // a fat arrow that draws itself from (x1,y1) to (x2,y2)
  K.arrow = (t, x1, y1, x2, y2, { color = "#ff5a5f", width = 18 } = {}) => {
    const g = el("g", { opacity: 0 });
    const ang = Math.atan2(y2 - y1, x2 - x1), hl = width * 2.6;
    const ex = x2 - Math.cos(ang) * hl * 0.8, ey = y2 - Math.sin(ang) * hl * 0.8;
    const line = el("path", { d: `M${x1} ${y1} L${ex} ${ey}`, stroke: color, "stroke-width": width, "stroke-linecap": "round",
      fill: "none" }, g);
    const p1 = [x2, y2], p2 = [x2 - Math.cos(ang - 0.5) * hl, y2 - Math.sin(ang - 0.5) * hl],
      p3 = [x2 - Math.cos(ang + 0.5) * hl, y2 - Math.sin(ang + 0.5) * hl];
    const head = el("polygon", { points: `${p1} ${p2} ${p3}`, fill: color, stroke: color, "stroke-width": 4,
      "stroke-linejoin": "round" }, g);
    K.tl.set(g, { opacity: 1 }, K.at(t));
    K.draw(line, t, 0.35);
    K.tl.fromTo(head, { scale: 0, transformOrigin: `${x2}px ${y2}px` }, { scale: 1, duration: 0.2, immediateRender: false },
      K.at(t + 0.3));
    return g;
  };
  // a big label in a pill (2-3 words), popping in on its word
  K.label = (t, text, x, y, { bg = "#23303b", fg = "#ffffff", size = 54, until = null } = {}) => {
    const g = el("g", { opacity: 0 });
    const w = Math.max(160, text.length * size * 0.58 + 70), h = size * 1.7;
    el("rect", { x: x - w / 2, y: y - h / 2, width: w, height: h, rx: h / 2, fill: bg }, g);
    const tx = el("text", { x, y: y + size * 0.36, "text-anchor": "middle", "font-size": size, "font-weight": 800,
      "font-family": "Inter, 'Helvetica Neue', Arial, sans-serif", fill: fg }, g);
    tx.textContent = text;
    K.pop(g, t);
    if (until != null) K.fadeOut(g, until, 0.25);
    return g;
  };
  // a number counting from a to b (inside an existing <text id=…>)
  K.count = (s, t0, t1, a, b, { suffix = "", decimals = 0 } = {}) => {
    const n = $(s); const o = { v: a };
    K.tl.fromTo(o, { v: a }, { v: b, duration: Math.max(0.1, t1 - t0), ease: "power1.out", immediateRender: true,
      onUpdate: () => { n.textContent = o.v.toFixed(decimals) + suffix; } }, K.at(t0));
  };
  // a red cross / green tick over something (wrong way vs right way)
  K.cross = (t, x, y, size = 200) => {
    const g = el("g", { opacity: 0 });
    el("line", { x1: x - size / 2, y1: y - size / 2, x2: x + size / 2, y2: y + size / 2, stroke: "#e63946", "stroke-width": 30,
      "stroke-linecap": "round" }, g);
    el("line", { x1: x + size / 2, y1: y - size / 2, x2: x - size / 2, y2: y + size / 2, stroke: "#e63946", "stroke-width": 30,
      "stroke-linecap": "round" }, g);
    return K.pop(g, t);
  };
  K.tick = (t, x, y, size = 200) => {
    const g = el("g", { opacity: 0 });
    el("path", { d: `M${x - size / 2} ${y} L${x - size / 8} ${y + size / 3} L${x + size / 2} ${y - size / 2.5}`, fill: "none",
      stroke: "#2a9d8f", "stroke-width": 32, "stroke-linecap": "round", "stroke-linejoin": "round" }, g);
    return K.pop(g, t);
  };
  // ── life: idle motion ─────────────────────────────────────
  K.float = (s, t0 = 0, t1 = 30, amp = 10, period = 2.2) => K.tl.to($(s), { y: `-=${amp}`, duration: period / 2, repeat:
    Math.max(1, Math.floor((t1 - t0) / (period / 2))), yoyo: true, ease: "sine.inOut" }, K.at(t0));
  K.breathe = (s, t0 = 0, t1 = 30, k = 1.03, period = 2.4) => K.tl.to($(s), { scale: k, transformOrigin: "50% 100%",
    duration: period / 2, repeat: Math.max(1, Math.floor((t1 - t0) / (period / 2))), yoyo: true, ease: "sine.inOut" }, K.at(t0));
  K.sway = (s, t0 = 0, t1 = 30, deg = 3, period = 2.6, origin = "50% 100%") => K.tl.fromTo($(s), { rotation: -deg,
    transformOrigin: origin }, { rotation: deg, duration: period / 2, repeat: Math.max(1, Math.floor((t1 - t0) / (period / 2))),
    yoyo: true, ease: "sine.inOut", immediateRender: false }, K.at(t0));
  K.wobble = (s, t) => K.tl.fromTo($(s), { scaleX: 1.15, scaleY: 0.85, transformOrigin: "50% 100%" },
    { scaleX: 1, scaleY: 1, duration: 0.8, ease: "elastic.out(1, 0.35)", immediateRender: false }, K.at(t));
  K.blink = (s, t0 = 0, t1 = 30, every = 2.6) => {
    for (let t = t0 + 0.8; t < t1; t += every) K.tl.to($(s), { scaleY: 0.1, transformOrigin: "50% 50%", duration: 0.07,
      repeat: 1, yoyo: true }, K.at(t));
  };
  // a white shine sweeping across a shape's box (glass, ice, metal, a phone screen)
  K.glint = (s, t, d = 0.7) => {
    const target = $(s); if (!target || !target.getBBox) return;
    const b = target.getBBox();
    const g = el("rect", { x: b.x - b.width * 0.3, y: b.y, width: Math.max(14, b.width * 0.12), height: b.height,
      fill: "#ffffff", opacity: 0, transform: `skewX(-18)` }, target.parentNode);
    K.tl.fromTo(g, { x: 0, opacity: 0 }, { x: b.width * 1.3, opacity: 0.7, duration: d * 0.5, ease: "power1.in",
      immediateRender: false }, K.at(t));
    K.tl.to(g, { opacity: 0, duration: d * 0.5 }, K.at(t + d * 0.5));
  };
  // camera move for the whole picture: slow pan (dx, dy) — background layers can move less (parallax)
  K.pan = (t0, t1, dx = 0, dy = 0) => K.tl.to("#cam", { x: `+=${dx}`, y: `+=${dy}`, duration: Math.max(0.2, t1 - t0),
    ease: "sine.inOut" }, K.at(t0));
  K.parallax = (layers, t0, t1, dx = -60, dy = 0) => {          // layers: [["#s1_wall", 0.3], ["#s1_front", 1.4]]
    for (const [s, k] of layers) K.tl.to($(s), { x: `+=${dx * k}`, y: `+=${dy * k}`, duration: Math.max(0.2, t1 - t0),
      ease: "sine.inOut" }, K.at(t0));
  };
  // ── liquids and air ───────────────────────────────────────
  K.pour = (t0, t1, { x1 = 540, y1 = 560, x2 = 540, y2 = 1000, color = "#5aa9e6", width = 34 } = {}) => {
    const mx = (x1 + x2) / 2 + 30;
    const p = el("path", { d: `M${x1} ${y1} Q ${mx} ${(y1 + y2) / 2} ${x2} ${y2}`, fill: "none", stroke: color,
      "stroke-width": width, "stroke-linecap": "round", opacity: 0.95 });
    const hl = el("path", { d: `M${x1 - width * 0.2} ${y1} Q ${mx - width * 0.2} ${(y1 + y2) / 2} ${x2 - width * 0.2} ${y2}`,
      fill: "none", stroke: "#ffffff", "stroke-width": width * 0.22, "stroke-linecap": "round", opacity: 0.6,
      "stroke-dasharray": "40 50" });
    K.draw(p, t0, 0.3); K.draw(hl, t0, 0.3);
    K.tl.to(hl, { strokeDashoffset: -900, duration: Math.max(0.3, t1 - t0), ease: "none" }, K.at(t0 + 0.3));
    K.tl.to([p, hl], { opacity: 0, duration: 0.25 }, K.at(t1));
    K.ripple(t0 + 0.3, { x: x2, y: y2, color: "#ffffff", n: Math.max(2, Math.round((t1 - t0) / 0.5)) });
  };
  K.splash = (t, { x = 540, y = 1000, color = "#5aa9e6", n = 10, size = 140 } = {}) => {
    for (let i = 0; i < n; i++) {
      const a = Math.PI * (1.1 + 0.8 * (i / (n - 1))), r = 8 + (i % 3) * 5;
      const c = el("circle", { cx: x, cy: y, r, fill: color, stroke: "#23303b", "stroke-width": 3, opacity: 0 });
      K.tl.fromTo(c, { opacity: 1, x: 0, y: 0 }, { x: Math.cos(a) * size * (0.6 + (i % 4) / 6), y: Math.sin(a) * size * 0.9,
        duration: 0.35, ease: "power2.out", immediateRender: false }, K.at(t));
      K.tl.to(c, { y: `+=${size * 0.6}`, opacity: 0, duration: 0.35, ease: "power2.in" }, K.at(t + 0.35));
    }
  };
  K.ripple = (t, { x = 540, y = 1000, color = "#ffffff", n = 2, size = 120 } = {}) => {
    for (let i = 0; i < n; i++) {
      const e = el("ellipse", { cx: x, cy: y, rx: 10, ry: 4, fill: "none", stroke: color, "stroke-width": 6, opacity: 0 });
      K.tl.fromTo(e, { attr: { rx: 10, ry: 4 }, opacity: 0.9 }, { attr: { rx: size, ry: size * 0.3 }, opacity: 0, duration: 0.9,
        ease: "power1.out", immediateRender: false }, K.at(t + i * 0.45));
    }
  };
  K.steam = (t0, t1, { x = 540, y = 900, n = 4, color = "#ffffff" } = {}) => {
    for (let i = 0; i < n; i++) {
      const xx = x + (i - (n - 1) / 2) * 50;
      const p = el("path", { d: `M${xx} ${y} q 30 -50 0 -100 q -30 -50 0 -100`, fill: "none", stroke: color, "stroke-width": 22,
        "stroke-linecap": "round", opacity: 0, filter: "url(#soft)" });
      for (let t = t0 + i * 0.35; t < t1; t += 1.4) {
        K.tl.fromTo(p, { y: 0, opacity: 0, scale: 0.8, transformOrigin: "50% 100%" }, { y: -140, opacity: 0.85, scale: 1.2,
          duration: 0.7, ease: "sine.out", immediateRender: false }, K.at(t));
        K.tl.to(p, { opacity: 0, y: -220, duration: 0.6 }, K.at(t + 0.7));
      }
    }
  };
  // frost / ice crystals spreading over an area (x, y, w, h)
  K.frost = (t0, t1, { x = 300, y = 700, w = 480, h = 400, n = 22, color = "#ffffff" } = {}) => {
    for (let i = 0; i < n; i++) {
      const cx = x + ((i * 173) % w), cy = y + ((i * 97) % h), s = 14 + (i % 4) * 6;
      const g = el("g", { opacity: 0 });
      for (let k = 0; k < 3; k++) el("line", { x1: cx - s, y1: cy, x2: cx + s, y2: cy, stroke: color, "stroke-width": 4,
        "stroke-linecap": "round", transform: `rotate(${k * 60} ${cx} ${cy})` }, g);
      K.tl.fromTo(g, { opacity: 0, scale: 0, transformOrigin: `${cx}px ${cy}px` }, { opacity: 0.9, scale: 1, duration: 0.3,
        immediateRender: false }, K.at(t0 + (t1 - t0) * (i / n)));
    }
  };
  // floating particles: dust, snow, fizz, sparks (dir up|down)
  K.particles = (t0, t1, { x = 100, y = 520, w = 880, h = 720, n = 18, color = "#ffffff", r = 6, dir = "down" } = {}) => {
    for (let i = 0; i < n; i++) {
      const px = x + ((i * 211) % w), py = y + ((i * 131) % h), rr = r * (0.6 + (i % 3) * 0.3);
      const c = el("circle", { cx: px, cy: py, r: rr, fill: color, opacity: 0.0 });
      K.tl.fromTo(c, { opacity: 0, y: 0, x: 0 }, { opacity: 0.85, y: (dir === "up" ? -1 : 1) * (80 + (i % 5) * 30),
        x: ((i % 2) ? 1 : -1) * 25, duration: Math.max(0.5, t1 - t0), ease: "sine.inOut", immediateRender: false }, K.at(t0));
    }
  };
  window.K = K;
})();

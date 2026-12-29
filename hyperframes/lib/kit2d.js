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
  // falls in from above the screen (h = how far; default: from fully off-screen)
  K.drop = (s, t, h = null, d = 0.7) => {
    const e = $(s); if (!e) return;
    if (h == null) { let b = { y: 700, height: 0 }; try { b = e.getBBox(); } catch (_) {} h = Math.max(700, b.y + b.height + 80); }
    K.tl.fromTo(e, { y: -h, opacity: 1 }, { y: 0, duration: d, ease: "bounce.out", immediateRender: true }, K.at(t));
  };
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
  K.zoom = (t, k, cx = 540, cy = 880, d = 0.7) => {
    k = Math.min(1.4, Math.max(0.7, k));
    cx = Math.min(780, Math.max(300, cx)); cy = Math.min(1120, Math.max(640, cy));   // aim at the scene's content
    return K.tl.to("#cam", { scale: k, x: (540 - cx * k), y: (880 - cy * k), svgOrigin: "0 0", duration: d,
      ease: "power2.inOut" }, K.at(t));
  };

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
    if (x == null) x = 540;
    if (y == null) y = 600;
    const g = el("g", { opacity: 0 }, $("#hud") || undefined);       // on top, not moved by zooms
    let w = Math.max(160, text.length * size * 0.58 + 70);
    if (w > 880) { size = Math.max(30, size * 880 / w); w = 880; }
    const h = size * 1.7;
    x = Math.min(990 - w / 2, Math.max(90 + w / 2, x));          // never under the title or captions or off-screen
    y = Math.min(1240 - h / 2, Math.max(520 + h / 2, y));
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
    let host = target.parentNode, maskAttr = {};
    if (target._sp || target._pp) {                    // a real picture: the shine stays inside its outline
      const im = (target._sp || target._pp).im, mid = `m_${Math.random().toString(36).slice(2, 8)}`;
      const root = $("#stage"); let defs = root.querySelector("defs"); if (!defs) defs = el("defs", {}, root);
      const m = el("mask", { id: mid, maskUnits: "userSpaceOnUse", x: 0, y: 0, width: 1080, height: 1920,
        style: "mask-type:alpha" }, defs);
      el("image", { href: im.getAttribute("href"), x: im.getAttribute("x"), y: im.getAttribute("y"),
        width: im.getAttribute("width"), height: im.getAttribute("height"), preserveAspectRatio: "xMidYMax meet" }, m);
      host = el("g", { mask: `url(#${mid})` }, target);
      maskAttr = { opacity: 0 };
    }
    const g = el("rect", { x: b.x - b.width * 0.3, y: b.y, width: Math.max(14, b.width * 0.12), height: b.height,
      fill: "#ffffff", opacity: 0, transform: `skewX(-18)`, ...maskAttr }, host);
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
  // ── 2.5D: shapes that look 3D (lit from the top-left), and can turn ──────────────
  const hex = (c) => { c = c.replace("#", ""); if (c.length === 3) c = c.split("").map((x) => x + x).join("");
    return [0, 2, 4].map((i) => parseInt(c.substr(i, 2), 16)); };
  const toHex = (a) => "#" + a.map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0")).join("");
  K.shade = (c, f) => { const a = hex(c); return toHex(a.map((v) => (f >= 0 ? v + (255 - v) * f : v * (1 + f)))); };
  let gid = 0;
  const defs = () => { let d = svg().querySelector("defs#kdefs");
    if (!d) { d = document.createElementNS(NS, "defs"); d.id = "kdefs"; svg().prepend(d); } return d; };
  const grad = (stops, x2 = 0, y2 = 1, radial = null) => {
    const id = `kg${gid++}`;
    const g = document.createElementNS(NS, radial ? "radialGradient" : "linearGradient");
    g.id = id;
    if (radial) { g.setAttribute("cx", radial[0]); g.setAttribute("cy", radial[1]); g.setAttribute("r", radial[2]); }
    else { g.setAttribute("x1", 0); g.setAttribute("y1", 0); g.setAttribute("x2", x2); g.setAttribute("y2", y2); }
    for (const [o, c, op] of stops) { const s = document.createElementNS(NS, "stop"); s.setAttribute("offset", o);
      s.setAttribute("stop-color", c); if (op != null) s.setAttribute("stop-opacity", op); g.appendChild(s); }
    defs().appendChild(g); return `url(#${id})`;
  };
  const LIGHT = [-0.55, 0.75, 0.38];         // from the top-left, a bit towards the viewer
  const EL = 0.42;                            // camera looks down ~24 degrees
  const parentOf = (o) => (o.parent ? $(o.parent) : layer());
  // contact shadow (ambient occlusion) under an object
  K.contact = (x, y, w, parent, k = 1) => el("ellipse", { cx: x, cy: y, rx: w * 0.62 * k, ry: w * 0.12 * k,
    fill: grad([[0, "#0f1820", 0.5], [1, "#0f1820", 0]], 0, 0, ["0.5", "0.5", "0.5"]) }, parent);
  // ── materials: what a thing is made of decides how its faces are drawn ──
  let rnd = 1;
  const rand = () => { rnd = (rnd * 16807) % 2147483647; return (rnd - 1) / 2147483646; };
  const MAT = {
    ice: { color: "#cdeefc", face: 0.5, top: 0.72, edge: "#ffffff", edgeW: 9, frost: 0.45, cracks: 4, bubbles: 7,
      streak: 0.55, caustic: "#9fdcff" },
    ice_cloudy: { color: "#e6f4fa", face: 0.82, top: 0.9, edge: "#ffffff", edgeW: 8, frost: 0.55, cracks: 2, bubbles: 12,
      core: 0.75, streak: 0.4, caustic: "#bfe6ff" },
    glass: { color: "#e3f5fb", face: 0.16, top: 0.22, edge: "#ffffff", edgeW: 6, streak: 0.7, caustic: "#cfefff" },
    water: { color: "#5aa9e6", face: 0.62, top: 0.75, edge: "#bfe6ff", edgeW: 5, streak: 0.45, ripples: 3 },
    metal: { color: "#b9c4cc", face: 1, top: 1, bands: true, streak: 0.8 },
    wood: { color: "#c98b55", face: 1, top: 1, grain: 9 },
    cardboard: { color: "#c49a6c", face: 1, top: 1, flutes: true },
    plastic: { face: 1, top: 1, streak: 0.45 },
    rubber: { color: "#2f3338", face: 1, top: 1 },
    matte: { face: 1, top: 1 },
  };
  let cid = 0;
  const clipFor = (poly) => {
    const id = `kc${cid++}`, cp = document.createElementNS(NS, "clipPath"); cp.id = id;
    const p = document.createElementNS(NS, "polygon"); cp.appendChild(p); defs().appendChild(cp);
    return { id, p };
  };
  // details drawn inside a face (clipped to it): frost, cracks, bubbles, grain, reflection bands
  const faceDetails = (g, m, kind, box) => {
    const clip = clipFor(); const grp = el("g", { "clip-path": `url(#${clip.id})` }, g);
    const [bx, by, bw, bh] = box;
    if (m.core) el("ellipse", { cx: bx + bw / 2, cy: by + bh / 2, rx: bw * 0.32, ry: bh * 0.3, fill: "#ffffff",
      opacity: m.core, filter: "url(#soft)" }, grp);
    if (m.frost) el("rect", { x: bx, y: by, width: bw, height: bh, filter: "url(#frost)", opacity: kind === "top" ? m.frost : m.frost * 0.55 }, grp);
    if (m.bands) for (let i = 0; i < 4; i++) el("rect", { x: bx, y: by + bh * (0.12 + i * 0.22), width: bw, height: bh * (i % 2 ? 0.05 : 0.11),
      fill: i % 2 ? "#5e6b75" : "#ffffff", opacity: i % 2 ? 0.35 : 0.65 }, grp);
    if (m.grain && kind !== "top") for (let i = 0; i < m.grain; i++) { const yy = by + bh * (i + 0.5) / m.grain;
      el("path", { d: `M${bx} ${yy} q ${bw * 0.25} ${bh * 0.04 * (rand() - 0.5) * 4} ${bw * 0.5} 0 t ${bw * 0.5} 0`, fill: "none",
        stroke: "#7a4a26", "stroke-width": 3, opacity: 0.35 }, grp); }
    if (m.grain && kind === "top") for (let i = 0; i < m.grain; i++) { const xx = bx + bw * (i + 0.5) / m.grain;
      el("path", { d: `M${xx} ${by} q ${bw * 0.02} ${bh * 0.5} 0 ${bh}`, fill: "none", stroke: "#7a4a26", "stroke-width": 3, opacity: 0.3 }, grp); }
    if (m.flutes && kind !== "top") el("rect", { x: bx, y: by + bh * 0.48, width: bw, height: 6, fill: "#8a6440", opacity: 0.5 }, grp);
    if (m.cracks && kind !== "top") for (let i = 0; i < m.cracks; i++) { let px = bx + bw * (0.2 + rand() * 0.6), py = by + bh * (0.2 + rand() * 0.6);
      let d = `M${px} ${py}`; for (let k = 0; k < 3; k++) { px += (rand() - 0.5) * bw * 0.22; py += (rand() - 0.3) * bh * 0.2; d += ` L${px} ${py}`; }
      el("path", { d, fill: "none", stroke: "#ffffff", "stroke-width": 3, opacity: 0.7, "stroke-linecap": "round" }, grp); }
    if (m.bubbles && kind !== "top") for (let i = 0; i < m.bubbles; i++) { const r = 2.5 + rand() * 5;
      el("circle", { cx: bx + bw * (0.15 + rand() * 0.7), cy: by + bh * (0.2 + rand() * 0.65), r, fill: "#ffffff", opacity: 0.85 }, grp); }
    if (m.ripples && kind === "top") for (let i = 0; i < m.ripples; i++) el("ellipse", { cx: bx + bw / 2, cy: by + bh / 2,
      rx: bw * (0.15 + i * 0.13), ry: bh * (0.15 + i * 0.13), fill: "none", stroke: "#ffffff", "stroke-width": 3, opacity: 0.45 }, grp);
    return clip;
  };
  // a box: centre-bottom at (x, y) on screen; w wide, h tall, d deep; yaw in degrees (turns it)
  // material: ice | ice_cloudy | glass | water | metal | wood | cardboard | plastic | rubber | matte
  // drawn objects stand on surfaces too (on: "table"; or snapped when just above/below one; air: true to fly)
  K._ground = (o) => {
    if (o.air || o.stack) return o;
    const w = o.w || (o.r ? o.r * 2 : 200), h = o.h || 200;
    const p = K.place(o, w, h);
    return Object.assign({}, o, { x: p.x, y: p.y });
  };
  K.box3d = (o) => {
    o = K._ground(o);
    const m = MAT[o.material] || null;
    const { x = 540, y = 1000, w = 300, h = 200, d = 200, yaw = 32, stroke = null,
      opacity = 1, id = null, shadow = true, round = 0 } = o;
    const color = o.color || (m && m.color) || "#e63946";
    const gloss = o.gloss != null ? o.gloss : (m && m.streak != null ? m.streak : 0.35);
    rnd = 7 + Math.round(x * 3 + y * 7 + w);
    const g = el("g", id ? { id, opacity } : { opacity }, parentOf(o));
    if (shadow) K.contact(x, y, Math.max(w, d) * 1.05, g);
    if (shadow && m && m.caustic) el("ellipse", { cx: x + w * 0.08, cy: y + 6, rx: w * 0.42, ry: Math.max(8, d * 0.08),
      fill: m.caustic, opacity: 0.45, filter: "url(#soft)" }, g);
    const faces = [0, 1, 2].map(() => el("polygon", { "stroke-linejoin": "round", stroke: stroke || "none",
      "stroke-width": stroke ? 3 : 0 }, g));
    const clips = m ? [faceDetails(g, m, "top", [x - w, y - h - d, w * 2, d * 1.2]),
      faceDetails(g, m, "side", [x - w, y - h - d * 0.3, w * 2, h + d * 0.6]),
      faceDetails(g, m, "side", [x - w, y - h - d * 0.3, w * 2, h + d * 0.6])] : null;
    const edges = m && m.edge ? [0, 1, 2].map(() => el("polygon", { fill: "none", stroke: m.edge, "stroke-width": m.edgeW,
      "stroke-linejoin": "round", opacity: 0.85 }, g)) : null;
    const shine = el("polygon", { fill: "#ffffff", opacity: gloss * 0.5 }, g);
    const streak = m && m.streak ? el("polygon", { fill: "#ffffff", opacity: m.streak * 0.6 }, g) : null;
    const state = { yaw };
    const top = grad([[0, K.shade(color, 0.42)], [1, K.shade(color, 0.18)]], 1, 1);
    if (m) { faces[0].setAttribute("fill-opacity", m.top); faces[1].setAttribute("fill-opacity", m.face);
      faces[2].setAttribute("fill-opacity", m.face); }
    const draw = () => {
      const a = (state.yaw * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a);
      const P = (X, Y, Z) => { const xr = X * c + Z * s, zr = -X * s + Z * c; return [x + xr, y - Y + zr * EL]; };
      const hw = w / 2, hd = d / 2;
      const B = [P(-hw, 0, -hd), P(hw, 0, -hd), P(hw, 0, hd), P(-hw, 0, hd)];
      const T = [P(-hw, h, -hd), P(hw, h, -hd), P(hw, h, hd), P(-hw, h, hd)];
      const sides = [[0, 1, [0, 0, -1]], [1, 2, [1, 0, 0]], [2, 3, [0, 0, 1]], [3, 0, [-1, 0, 0]]]
        .map(([i, j, n]) => ({ i, j, n: [n[0] * c + n[2] * s, 0, -n[0] * s + n[2] * c] }))
        .filter((f) => f.n[2] > 0.001).sort((p, q) => p.n[2] - q.n[2]);
      const pts = (arr) => arr.map((p) => p.join(",")).join(" ");
      faces[0].setAttribute("points", pts(T)); faces[0].setAttribute("fill", top);
      for (let k = 0; k < 2; k++) {
        const f = sides[k], poly = faces[k + 1];
        if (!f) { poly.setAttribute("points", ""); continue; }
        const lit = Math.max(0, f.n[0] * LIGHT[0] + f.n[2] * LIGHT[2]);
        poly.setAttribute("points", pts([B[f.i], B[f.j], T[f.j], T[f.i]]));
        poly.setAttribute("fill", K.shade(color, -0.32 + lit * 0.45));
        if (round) { poly.setAttribute("stroke", K.shade(color, -0.32 + lit * 0.45)); poly.setAttribute("stroke-width", round); }
      }
      if (round) { faces[0].setAttribute("stroke", K.shade(color, 0.3)); faces[0].setAttribute("stroke-width", round); }
      g.insertBefore(faces[0], shine);
      if (clips) {
        clips[0].p.setAttribute("points", faces[0].getAttribute("points"));
        clips[1].p.setAttribute("points", faces[1].getAttribute("points") || "");
        clips[2].p.setAttribute("points", faces[2].getAttribute("points") || "");
      }
      if (edges) for (let k = 0; k < 3; k++) edges[k].setAttribute("points", faces[k].getAttribute("points") || "");
      if (streak && sides[sides.length - 1]) {          // a bright diagonal streak on the front face
        const f = sides[sides.length - 1], a0 = B[f.i], a1 = B[f.j], b1 = T[f.j], b0 = T[f.i];
        const L = (p, q, u) => [p[0] + (q[0] - p[0]) * u, p[1] + (q[1] - p[1]) * u];
        const q1 = L(b0, b1, 0.18), q2 = L(b0, b1, 0.34), q3 = L(a0, a1, 0.1), q4 = L(a0, a1, -0.04);
        streak.setAttribute("points", pts([q1, q2, L(q3, q2, 0.15), L(q4, q1, 0.15)]));
      }
      const t0 = T[0], t1 = T[1], t3 = T[3];
      shine.setAttribute("points", pts([t0, [t0[0] + (t1[0] - t0[0]) * 0.5, t0[1] + (t1[1] - t0[1]) * 0.5],
        [t3[0] + (t1[0] - t0[0]) * 0.2, t3[1] + (t1[1] - t0[1]) * 0.2], t3]));
    };
    draw(); g._k = { state, draw }; return g;
  };
  // a cylinder (cup, can, jar, bottle body, plate when short): centre-bottom (x, y), radius r, height h
  K.cyl3d = (o) => {
    o = K._ground(o);
    const m = MAT[o.material] || null;
    const { x = 540, y = 1000, r = 90, h = 200, id = null, opacity = 1, shadow = true,
      open = false, inner = null, fill = 0 } = o;
    const color = o.color || (m && m.color) || "#9aa7b1";
    const g = el("g", id ? { id, opacity } : { opacity }, parentOf(o));
    if (shadow) K.contact(x, y, r * 2.1, g);
    const ry = r * EL;
    if (m && (o.material === "glass" || o.material === "ice")) {      // see-through: back rim, contents, front shine
      el("path", { d: `M${x - r} ${y - h} A${r} ${ry} 0 0 1 ${x + r} ${y - h}`, fill: "none", stroke: "#ffffff",
        "stroke-width": 4, opacity: 0.7 }, g);
      el("path", { d: `M${x - r} ${y - h} L${x - r} ${y} A${r} ${ry} 0 0 0 ${x + r} ${y} L${x + r} ${y - h} Z`, fill: color,
        "fill-opacity": m.face }, g);
      if (fill > 0) {                              // a drink inside, seen through the glass
        const fh = h * Math.min(1, fill), wr = r * 0.9;
        el("path", { d: `M${x - wr} ${y - fh} L${x - wr} ${y - 6} A${wr} ${wr * EL} 0 0 0 ${x + wr} ${y - 6} L${x + wr} ${y - fh} Z`,
          fill: inner || "#5aa9e6", opacity: 0.75 }, g);
        el("ellipse", { cx: x, cy: y - fh, rx: wr, ry: wr * EL, fill: K.shade(inner || "#5aa9e6", 0.35), opacity: 0.9 }, g);
      }
      el("path", { d: `M${x - r} ${y} A${r} ${ry} 0 0 0 ${x + r} ${y}`, fill: "none", stroke: "#ffffff", "stroke-width": 9,
        opacity: 0.8 }, g);
      el("ellipse", { cx: x, cy: y - h, rx: r, ry, fill: "none", stroke: "#ffffff", "stroke-width": 6, opacity: 0.95 }, g);
      el("rect", { x: x - r * 0.72, y: y - h + ry, width: r * 0.22, height: h - ry * 1.4, rx: r * 0.1, fill: "#ffffff", opacity: 0.55 }, g);
      el("rect", { x: x + r * 0.45, y: y - h + ry * 1.2, width: r * 0.07, height: h - ry * 2, rx: r * 0.03, fill: "#ffffff", opacity: 0.8 }, g);
      return g;
    }
    const body = grad([[0, K.shade(color, -0.3)], [0.28, K.shade(color, 0.35)], [0.45, K.shade(color, 0.12)],
      [1, K.shade(color, -0.42)]], 1, 0);
    el("path", { d: `M${x - r} ${y - h} L${x - r} ${y} A${r} ${ry} 0 0 0 ${x + r} ${y} L${x + r} ${y - h} Z`, fill: body }, g);
    el("ellipse", { cx: x, cy: y - h, rx: r, ry, fill: open ? K.shade(inner || color, -0.35) : grad([[0,
      K.shade(color, 0.45)], [1, K.shade(color, 0.15)]], 1, 1) }, g);
    if (open) el("ellipse", { cx: x, cy: y - h, rx: r, ry, fill: "none", stroke: K.shade(color, 0.5), "stroke-width": 5 }, g);
    el("rect", { x: x - r * 0.62, y: y - h + ry * 0.6, width: r * 0.16, height: h * 0.8, rx: r * 0.08, fill: "#ffffff",
      opacity: 0.45 }, g);
    return g;
  };
  // a sphere (ball, fruit, planet, bubble): centre (cx, cy), radius r
  K.sphere3d = (o) => {
    const { cx = 540, cy = 900, r = 120, id = null, shadow = true, floorY = null } = o;
    const color = o.color || "#ff8a3d";
    const g = el("g", id ? { id } : {}, parentOf(o));
    if (shadow) K.contact(cx, floorY != null ? floorY : cy + r, r * 2, g);
    if (o.material === "bubble" || o.material === "glass") {          // see-through: a rim and two shines
      el("circle", { cx, cy, r, fill: "#ffffff", "fill-opacity": 0.12, stroke: "#ffffff", "stroke-width": Math.max(2, r * 0.12),
        "stroke-opacity": 0.85 }, g);
      el("ellipse", { cx: cx - r * 0.35, cy: cy - r * 0.38, rx: r * 0.28, ry: r * 0.16, fill: "#ffffff", opacity: 0.9,
        transform: `rotate(-35 ${cx - r * 0.35} ${cy - r * 0.38})` }, g);
      el("circle", { cx: cx + r * 0.45, cy: cy + r * 0.42, r: r * 0.1, fill: "#ffffff", opacity: 0.7 }, g);
      return g;
    }
    el("circle", { cx, cy, r, fill: grad([[0, K.shade(color, 0.55)], [0.45, color], [1, K.shade(color, -0.45)]], 0, 0,
      ["0.36", "0.32", "0.75"]) }, g);
    el("ellipse", { cx: cx - r * 0.35, cy: cy - r * 0.4, rx: r * 0.22, ry: r * 0.14, fill: "#ffffff", opacity: 0.75,
      transform: `rotate(-35 ${cx - r * 0.35} ${cy - r * 0.4})` }, g);
    el("path", { d: `M${cx - r * 0.85} ${cy + r * 0.3} A${r} ${r} 0 0 0 ${cx + r * 0.6} ${cy + r * 0.78}`, fill: "none",
      stroke: K.shade(color, 0.35), "stroke-width": r * 0.06, opacity: 0.6, "stroke-linecap": "round" }, g);   // rim light
    return g;
  };
  // a surface in perspective (table top, counter, road, floor): front edge at y, width w, depth d
  K.slab = (o) => {
    const { x = 540, y = 1180, w = 1300, d = 420, t = 46, color = "#8b6b52", id = null, back = 0.72 } = o;
    const g = el("g", id ? { id } : {}, parentOf(o));
    const bw = w * back, yb = y - d * EL * 1.6;
    el("polygon", { points: `${x - w / 2},${y} ${x + w / 2},${y} ${x + bw / 2},${yb} ${x - bw / 2},${yb}`,
      fill: grad([[0, K.shade(color, -0.12)], [1, K.shade(color, 0.22)]], 0, 1) }, g);
    el("rect", { x: x - w / 2, y, width: w, height: t, fill: K.shade(color, -0.35) }, g);
    el("rect", { x: x - w / 2, y, width: w, height: 5, fill: K.shade(color, 0.45) }, g);
    return g;
  };
  // turn a box3d (or several) around its vertical axis over time: a real 3D-looking rotation
  K.spinY = (s, t0, t1, deg = 90, ease = "power1.inOut") => {
    const g = $(s); if (!g || !g._k) return;
    const st = g._k.state, start = st.yaw;
    const o = { v: 0 };
    K.tl.fromTo(o, { v: 0 }, { v: 1, duration: Math.max(0.1, t1 - t0), ease, immediateRender: false,
      onUpdate: () => { st.yaw = start + deg * o.v; g._k.draw(); } }, K.at(t0));
  };
  // ── LAYOUT: surfaces things stand on, real sizes, and keeping everything on screen ──
  const SAFE = { x0: 90, x1: 990, y0: 500, y1: 1240 };
  const clamp = (v, a, b) => (a > b ? (a + b) / 2 : Math.min(b, Math.max(a, v)));
  K.SAFE = SAFE;
  K._surf = { floor: { y: 1240, x0: SAFE.x0, x1: SAFE.x1 } };
  K.ppm = 1200;                                        // pixels per metre in this scene
  K.view = (ppm) => { K.ppm = Math.max(120, Math.min(6000, ppm)); return K.ppm; };
  K.px = (m) => m * K.ppm;                             // a real size in metres → pixels at this scene's scale
  K.surface = (name, y, x0 = SAFE.x0, x1 = SAFE.x1) => { K._surf[name] = { y, x0, x1 }; return K._surf[name]; };
  // a floor across the scene (registers "floor")
  K.floor = (o = {}) => {
    const { y = 1240, color = "#b9a38a", id = null } = o;
    K.surface("floor", y);
    return K.slab({ x: 540, y, w: 1500, d: 520, t: 700, color, id, parent: o.parent });
  };
  // a table / counter top with a front (registers it as a surface, default name "table")
  K.table = (o = {}) => {
    const { name = "table", y = 1060, x0 = 150, x1 = 930, depth = 260, color = null, material = "wood", id = null,
      front = 180 } = o;
    const c = color || (MAT[material] && MAT[material].color) || "#a87a52";
    const g = el("g", id ? { id } : {}, parentOf(o));
    K.slab({ x: (x0 + x1) / 2, y, w: x1 - x0, d: depth, t: front, color: c, back: 0.86, parent: g });
    K.surface(name, y, x0 + 20, x1 - 20);
    return g;
  };
  // where an object of size w×h goes: bottom-centre on a surface (or the nearest one if it is just above/below
  // one), always fully inside the safe area. air:true keeps the given y (things that fly, fall or float).
  const SNAP = 70;
  K.place = (o, w, h) => {
    let x = o.x != null ? o.x : 540, y = o.y;
    let s = o.on ? K._surf[o.on] : null;
    if (!s && !o.air) {
      if (y == null) s = K._surf.floor;
      else {                                           // just above or below a surface → it stands on it
        let best = null;
        for (const k in K._surf) { const c = K._surf[k], dd = y - c.y;
          if (dd > -SNAP && dd < SNAP && x >= c.x0 - 40 && x <= c.x1 + 40 && (!best || Math.abs(dd) < Math.abs(y - best.y))) best = c; }
        s = best;
      }
    }
    if (s) { y = s.y; x = clamp(x, s.x0 + w * 0.5, s.x1 - w * 0.5); }
    if (y == null) y = SAFE.y1;
    let k = 1;                                         // too big for the space above it → shrink to fit
    if (h > y - SAFE.y0) k = Math.min(k, (y - SAFE.y0) / h);
    if (w > SAFE.x1 - SAFE.x0) k = Math.min(k, (SAFE.x1 - SAFE.x0) / w);
    w *= k; h *= k;
    x = clamp(x, SAFE.x0 + w / 2, SAFE.x1 - w / 2);
    y = Math.min(y, SAFE.y1);
    return { x, y, w, h, shrunk: k < 0.999 };
  };
  // ── REAL PICTURES: rendered 3D objects, photo cut-outs, people, photo backgrounds (window.PICS) ──
  const P = () => window.PICS || { objects: {}, backgrounds: {} };
  const nearest = (angles, yaw) => angles.reduce((b, a) => (Math.abs(a - yaw) < Math.abs(b - yaw) ? a : b), angles[0]);
  const key3 = (a) => String(Number(a).toFixed(1));
  // a real object picture standing with its bottom-centre at (x, y), h pixels tall, seen from `yaw` degrees
  K.sprite = (key, o = {}) => {
    const v = P().objects[key]; if (!v) return null;
    const { yaw = v.angles ? nearest(v.angles, -20) : 0, id = null, shadow = true } = o;
    const g = el("g", id ? { id } : {}, parentOf(o));
    const a = v.angles ? nearest(v.angles, yaw) : 0;
    const asp = (v.aspect && v.aspect[key3(a)]) || 1;
    let h0 = o.h;                                      // no h → its REAL size at this scene's scale
    if (h0 == null) { const big = (v.real_m || 0.3) * K.ppm; h0 = asp >= 1 ? big / asp : big; }
    const pl = K.place(o, h0 * asp, h0), x = pl.x, y = pl.y, h = pl.h, w = pl.w;
    if (shadow) K.contact(x, y - h * 0.02, w * 0.95, g);
    const im = el("image", { href: v.files[key3(a)], x: x - w / 2, y: y - h, width: w, height: h,
      preserveAspectRatio: "xMidYMax meet", filter: o.filter || "" }, g);
    g._sp = { v, im, x, y, h, yaw: a };
    return g;
  };
  // turn a real object: steps through its rendered angles between t0 and t1 (looks like it rotates)
  K.turnSprite = (s, t0, t1, toYaw) => {
    const g = $(s); if (!g || !g._sp || !g._sp.v.angles || g._sp.v.angles.length < 2) return;
    const sp = g._sp, from = sp.yaw, o = { v: 0 };
    const set = (yaw) => { const a = nearest(sp.v.angles, yaw), asp = sp.v.aspect[key3(a)] || 1, w = sp.h * asp;
      sp.im.setAttribute("href", sp.v.files[key3(a)]); sp.im.setAttribute("x", sp.x - w / 2); sp.im.setAttribute("width", w); };
    K.tl.fromTo(o, { v: 0 }, { v: 1, duration: Math.max(0.1, t1 - t0), ease: "none", immediateRender: false,
      onUpdate: () => set(from + (toYaw - from) * o.v) }, K.at(t0));
  };
  // a real-looking person (MakeHuman) in a pose, bottom-centre at (x, y), h pixels tall
  K.person = (key, o = {}) => {
    const v = P().objects[key]; if (!v || !v.poses) return null;
    const { pose = Object.keys(v.poses)[0], id = null } = o;
    const g = el("g", id ? { id } : {}, parentOf(o));
    const asp = v.aspect[pose] || 0.4;
    let frac = o.crop === "chest" ? 0.32 : o.crop === "waist" ? 0.48 : 1;
    let H = o.h != null ? o.h / frac : (v.real_m || 1.72) * K.ppm;          // H = whole-body height
    const yb = o.on ? (K._surf[o.on] || K._surf.floor).y : (o.y != null ? Math.min(o.y, SAFE.y1) : K._surf.floor.y);
    const room = yb - SAFE.y0;
    if (H * frac > room) {                             // taller than the space: a closer crop, then shrink
      frac = Math.max(0.32, room / H);
      if (H * frac > room) H = room / frac;
    }
    const h = H * frac, w = H * asp;
    const x = clamp(o.x != null ? o.x : 540, SAFE.x0 + w * 0.3, SAFE.x1 - w * 0.3), y = yb;
    let host = g;
    if (frac < 1) {                                    // show only the top part, bottom edge at y
      const root = $("#stage"); let defs = root.querySelector("defs"); if (!defs) defs = el("defs", {}, root);
      const cid = `pc_${Math.random().toString(36).slice(2, 8)}`, cp = el("clipPath", { id: cid }, defs);
      el("rect", { x: x - H, y: y - h - 20, width: 2 * H, height: h + 20 }, cp);
      host = el("g", { "clip-path": `url(#${cid})` }, g);
    } else K.contact(x, y - 4, w * 1.1, g);
    const top = y - h;
    const im = el("image", { href: v.poses[pose], x: x - w / 2, y: top, width: w, height: H,
      preserveAspectRatio: "xMidYMin meet" }, host);
    g._pp = { v, im, x, y, h: H, top };
    return g;
  };
  K.pose = (s, t, pose) => {
    const g = $(s); if (!g || !g._pp || !g._pp.v.poses[pose]) return;
    const pp = g._pp, asp = pp.v.aspect[pose] || 0.4, w = pp.h * asp, prev = {};
    K.tl.call(() => { pp.im.setAttribute("href", pp.v.poses[pose]); pp.im.setAttribute("x", pp.x - w / 2);
      pp.im.setAttribute("width", w); pp.im.setAttribute("y", pp.top); }, [], K.at(t));
    K.tl.fromTo(g, { scaleY: 0.97, transformOrigin: "50% 100%" }, { scaleY: 1, duration: 0.25, ease: "back.out(2)",
      immediateRender: false }, K.at(t));
  };
  // a real photo background that moves in 3D: every pixel is moved by its depth (pan.png / push.png maps)
  K.photoBg = (key, o = {}) => {
    const v = P().backgrounds[key]; if (!v) return null;
    const id = o.id || `bg_${key}`, [W, H] = v.size || [1080, 1920];
    const x = (1080 - W) / 2, y = (1920 - H) * 0.45, root = $("#stage");
    let defs = root.querySelector("defs"); if (!defs) defs = el("defs", {}, root);
    const f = el("filter", { id: `${id}_f`, filterUnits: "userSpaceOnUse", primitiveUnits: "userSpaceOnUse",
      x, y, width: W, height: H, "color-interpolation-filters": "sRGB" }, defs);
    el("feImage", { href: v.pan, x, y, width: W, height: H, preserveAspectRatio: "none", result: "pm" }, f);
    el("feImage", { href: v.push, x, y, width: W, height: H, preserveAspectRatio: "none", result: "qm" }, f);
    const dp = el("feDisplacementMap", { in: "SourceGraphic", in2: "pm", scale: 0, xChannelSelector: "R",
      yChannelSelector: "G", result: "a" }, f);
    const dq = el("feDisplacementMap", { in: "a", in2: "qm", scale: 0, xChannelSelector: "R", yChannelSelector: "G" }, f);
    const g = el("g", { id }, parentOf(o));
    el("image", { href: v.photo, x, y, width: W, height: H, preserveAspectRatio: "none", filter: `url(#${id}_f)` }, g);
    g._bg = { dp, dq, pan: { v: 0 }, push: { v: 0 } };
    K._bgLast = g;
    if (o.auto !== false) K.photoPush(0, window.__dur || 4, o.push || 0.35, g);
    return g;
  };
  const bgOf = (g) => (g && g._bg ? g : ($(g) && $(g)._bg ? $(g) : K._bgLast));
  // the camera slides sideways through the photo: amount -1..1 (near things move most)
  K.photoPan = (t0, t1, amount = 0.5, g = null) => {
    const b = bgOf(g); if (!b) return; const st = b._bg;
    K.tl.to(st.pan, { v: amount * 90, duration: Math.max(0.1, t1 - t0), ease: "sine.inOut", immediateRender: false,
      onUpdate: () => st.dp.setAttribute("scale", st.pan.v) }, K.at(t0));
  };
  // the camera pushes into the photo: amount 0..1 (near things grow faster than far ones, like a real dolly)
  K.photoPush = (t0, t1, amount = 0.5, g = null) => {
    const b = bgOf(g); if (!b) return; const st = b._bg;
    K.tl.to(st.push, { v: amount * 120, duration: Math.max(0.1, t1 - t0), ease: "sine.inOut", immediateRender: false,
      onUpdate: () => st.dq.setAttribute("scale", st.push.v) }, K.at(t0));
  };
  window.K = K;
})();

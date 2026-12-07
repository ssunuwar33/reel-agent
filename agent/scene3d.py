"""Turns each script scene into its own animated Three.js world, rendered with HyperFrames, and joins
the scenes with transitions.

The writer plans a small "scene3d" spec per scene (world, particles, camera move, objects, character).
sanitize() makes any spec safe and complete (and invents one from the line's words if it's missing),
render_scene() renders it, and join_with_transitions() stitches all scenes with FFmpeg xfade.
"""
import json
import random
import re
import shutil
import subprocess

from .config import CFG, ROOT, log

V = CFG["video"]
W, H, FPS = V["width"], V["height"], V["fps"]
CHARACTER = bool(V.get("character", False))   # cartoon presenter on/off
HF_BIN = ROOT / "node_modules" / ".bin" / "hyperframes"
NODE = ROOT / "node_modules"

WORLDS = ["space", "sky_day", "sunset", "night_city", "ocean", "desert", "lab", "forest", "snow", "storm", "abstract", "studio"]
OBJECTS = ["earth", "sun", "moon", "planet", "star", "rocket", "satellite", "airplane", "car", "phone", "lightbulb",
           "brain", "heart", "cell", "virus", "drop", "mountain", "tree", "city", "cloud", "lightning", "fire",
           "snowflake", "magnet", "gear", "coin", "chart", "arrow", "clock", "crystal", "battery", "chip",
           "magnifier", "cube", "sphere", "ring", "pyramid", "label", "character"]
PRESETS = ["planet", "atom", "dna", "molecule", "galaxy", "blackhole"]
ANIMS = ["pop_in", "fly_in_left", "fly_in_right", "drop_in", "grow", "spin", "bob", "float", "pulse", "orbit", "wobble", "none"]
CAMERAS = ["dolly_in", "dolly_out", "orbit", "pan_left", "pan_right", "rise", "crane_down", "shake"]
ACTIONS = ["explain", "wave", "point", "walk", "jump", "think", "surprised", "idle"]
PARTICLES = ["none", "stars", "dust", "rain", "snow", "bubbles", "sparks", "fireflies"]
GROUNDS = ["none", "grid", "water", "grass", "sand", "floor", "snow"]
TRANSITIONS = ["fade", "slideup", "slideleft", "zoomin", "circleopen", "smoothup", "wipeleft", "radial", "dissolve",
               "coverup", "revealleft", "fadewhite", "squeezev", "diagtl", "hlwind"]
SFX = ["none", "pop", "ding", "sparkle", "riser", "impact"]
MOODS = ["upbeat", "chill", "epic", "mysterious"]

# words in a line → a fitting object, used when the writer didn't plan the scene
KEYWORDS = [
    (r"\b(earth|planet earth|world|globe)\b", "earth"), (r"\bsun|solar|sunlight\b", "sun"), (r"\bmoon", "moon"),
    (r"\bsaturn|jupiter|mars|planet", "planet"), (r"\brocket|launch|isro|nasa|spacex", "rocket"), (r"\bsatellite|orbit", "satellite"),
    (r"\bplane|flight|fly|aircraft", "airplane"), (r"\bcar|engine|drive|traffic", "car"), (r"\bphone|app|screen|social media|scroll", "phone"),
    (r"\bidea|light|bulb|electric", "lightbulb"), (r"\bbrain|mind|think|memory|neuron", "brain"), (r"\bheart|blood|pulse", "heart"),
    (r"\bcell\b|cells\b", "cell"), (r"\bvirus|bacteria|germ|infection", "virus"), (r"\bwater|drop|rain|drink|ocean|sea", "drop"),
    (r"\bmountain|everest|himalaya", "mountain"), (r"\btree|forest|plant|leaf", "tree"), (r"\bcity|building|skyscraper|dubai|tower", "city"),
    (r"\bcloud|weather|monsoon", "cloud"), (r"\blightning|storm|thunder", "lightning"), (r"\bfire|heat|hot|burn|flame", "fire"),
    (r"\bcold|ice|snow|freez", "snowflake"), (r"\bmagnet", "magnet"), (r"\bhow .* work|machine|mechanism|gear", "gear"),
    (r"\bmoney|cost|price|coin|rupee|dollar|dirham", "coin"), (r"\bgrow|percent|data|faster|more than|record", "chart"),
    (r"\btime|clock|second|minute|hour|year", "clock"), (r"\bbattery|power|energy|charge", "battery"),
    (r"\bchip|computer|\bai\b|robot|tech", "chip"), (r"\bsearch|look closer|secret|actually", "magnifier"), (r"\bstar\b|stars\b", "star"),
]


def _hex(c):
    return c if isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c.strip()) else None


def _pick(v, allowed, default):
    v = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
    return v if v in allowed else default


def _num(v, lo, hi, default):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def _guess_object(text: str) -> str:
    low = text.lower()
    for pat, obj in KEYWORDS:
        if re.search(pat, low):
            return obj
    return "crystal"


GROUNDED = {"mountain", "tree", "city"}
GROUND_SLOTS = [(0.45, -0.45), (-0.5, -0.45), (0.0, -0.45), (0.6, -0.45)]
SLOTS = [(0.4, 0.3), (0.45, -0.3), (-0.45, 0.55), (0.05, 0.68), (0.5, 0.68), (-0.1, 0.25), (0.0, -0.35)]


def _box(o, x=None, y=None):
    """Screen footprint of an object in the -1..1 layout space: (x0, x1, y0, y1)."""
    x = o.get("x", 0) if x is None else x
    y = o.get("y", 0.15) if y is None else y
    s = float(o.get("scale", 1))
    if o["type"] == "character":
        return (x - 0.42 * s, x + 0.42 * s, y - 0.5 * s, y + 0.68 * s)
    if o["type"] == "label":
        return (x - 0.75, x + 0.75, y - 0.14, y + 0.14)
    big = 1.25 if o["type"] in ("earth", "sun", "moon", "planet", "brain", "cell", "virus", "sphere", "cloud", "city", "mountain", "chart") else 1.0
    return (x - 0.5 * s * big, x + 0.5 * s * big, y - 0.37 * s * big, y + 0.37 * s * big)


def _overlap(a, b):
    w = min(a[1], b[1]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[2], b[2])
    return max(0, w) * max(0, h)


def _spread(objs: list[dict]) -> None:
    """Lays objects out so they don't sit on top of each other (the character first, then labels, then the rest)."""
    objs.sort(key=lambda o: {"character": 0, "label": 1}.get(o["type"], 2))
    placed = []
    for o in objs:
        if o["type"] == "label":
            o["x"], o["z"] = 0.0, 0.6
            o["y"] = 0.6 if not any(_overlap(_box(o, 0, 0.6), b) > 0.02 for b in placed) else 0.05
        elif o["type"] != "character":
            others = sum(1 for q in objs if q["type"] not in ("character", "label"))
            cap = 1.4 if others == 1 else (1.15 if not placed or all(q["type"] in ("character", "label") for q in objs[:objs.index(o)]) else 0.85)
            o["scale"] = min(o.get("scale", 1), cap)
            if o["type"] in GROUNDED:
                o["y"] = -0.45
            for _ in range(6):
                if sum(_overlap(_box(o), b) for b in placed) <= 0.03:
                    break
                slots = GROUND_SLOTS if o["type"] in GROUNDED else SLOTS
                best = min(slots, key=lambda p: sum(_overlap(_box(o, *p), b) for b in placed))
                o["x"], o["y"] = best
                if sum(_overlap(_box(o), b) for b in placed) > 0.03:
                    o["scale"] = round(max(0.45, o["scale"] * 0.85), 2)
        placed.append(_box(o))


def sanitize(scenes: list[dict], seed: int = 1) -> list[dict]:
    """Returns one safe, complete spec per scene; also fixes transition/sfx fields on the scenes."""
    rnd = random.Random(seed)
    specs, prev_world = [], None
    for i, sc in enumerate(scenes):
        raw = sc.get("scene3d") if isinstance(sc.get("scene3d"), dict) else {}
        spec = {}
        preset = _pick(raw.get("preset"), PRESETS, None)
        if not raw and sc.get("visual_type") == "3d":
            preset = _pick(sc.get("model"), PRESETS, None)
        world = _pick(raw.get("world"), WORLDS, None)
        if not world or world == prev_world:
            world = rnd.choice([w for w in WORLDS if w != prev_world])
        spec["world"] = world
        if _hex(raw.get("sky_top")) and _hex(raw.get("sky_bottom")):
            spec["sky_top"], spec["sky_bottom"] = _hex(raw["sky_top"]), _hex(raw["sky_bottom"])
        if raw.get("particles"):
            spec["particles"] = _pick(raw.get("particles"), PARTICLES, "dust")
        if raw.get("ground"):
            spec["ground"] = _pick(raw.get("ground"), GROUNDS, "none")
        spec["camera"] = _pick(raw.get("camera"), CAMERAS, CAMERAS[(i + seed) % len(CAMERAS)])
        objs = []
        for o in (raw.get("objects") or [])[:4]:
            if not isinstance(o, dict):
                continue
            typ = _pick(o.get("type"), OBJECTS, None) or _guess_object(str(o.get("type", "")))
            item = {"type": typ, "x": _num(o.get("x"), -1, 1, 0), "y": _num(o.get("y"), -1, 1, 0.15),
                    "z": _num(o.get("z"), -1, 1, 0), "scale": _num(o.get("scale"), 0.3, 2.2, 1),
                    "anim": _pick(o.get("anim"), ANIMS, "pop_in")}
            if _hex(o.get("color")):
                item["color"] = _hex(o["color"])
            if _hex(o.get("accent")):
                item["accent"] = _hex(o["accent"])
            if typ == "label":
                item["text"] = str(o.get("text") or o.get("label") or "")[:24]
                if not item["text"]:
                    continue
            if typ == "character":
                item["action"] = _pick(o.get("action"), ACTIONS, "explain")
            objs.append(item)
        ch = raw.get("character") if CHARACTER else None
        if not CHARACTER:
            objs = [o for o in objs if o["type"] != "character"]
        if isinstance(ch, dict) and ch.get("present", True) and not any(o["type"] == "character" for o in objs):
            c = {"type": "character", "action": _pick(ch.get("action"), ACTIONS, "explain"),
                 "x": _num(ch.get("x"), -1, 1, -0.5), "y": _num(ch.get("y"), -1, 1, -0.45), "scale": _num(ch.get("scale"), 0.5, 1.6, 1)}
            for k in ("outfit", "skin", "hair"):
                if _hex(ch.get(k)):
                    c[k] = _hex(ch[k])
            objs.append(c)
        _spread(objs)
        solo = [o for o in objs if o["type"] not in ("label", "character")]
        if len(solo) == 1 and not any(o["type"] == "character" for o in objs) and solo[0]["type"] not in GROUNDED:
            has_label = any(o["type"] == "label" for o in objs)
            solo[0]["x"], solo[0]["y"] = 0.0, (-0.05 if has_label else 0.2)   # alone on screen → centre stage
        if not objs and not preset:
            objs = [{"type": _guess_object(sc.get("text", "") + " " + sc.get("visual", "")), "x": 0.25, "y": 0.2, "scale": 1.3, "anim": "pop_in"}]
        if preset and not objs:
            spec = {"preset": preset}
            if _hex(raw.get("color") or (sc.get("colors") or [None])[0]):
                spec["color"] = _hex(raw.get("color") or sc["colors"][0])
        spec["objects"] = objs
        specs.append(spec)
        prev_world = spec.get("world", prev_world)
        sc["transition"] = _pick(sc.get("transition"), TRANSITIONS, TRANSITIONS[(i * 3 + seed) % len(TRANSITIONS)])
        sc["sfx"] = _pick(sc.get("sfx"), SFX, "none")
    # make sure the presenter appears at least at the hook and the call to action
    if CHARACTER and specs and not any(o.get("type") == "character" for s in specs for o in s.get("objects", [])):
        for idx, act in ((0, "surprised"), (len(specs) - 1, "wave")):
            if "preset" not in specs[idx]:
                specs[idx]["objects"] = specs[idx]["objects"][:2] + [
                    {"type": "character", "action": act, "x": -0.5, "y": -0.45, "scale": 1, "anim": "pop_in"}]
    return specs


def mood_of(script: dict) -> str:
    return _pick(script.get("music_mood"), MOODS, "upbeat")


# ── rendering ─────────────────────────────────────────────────
def _run(cmd, cwd=None, timeout=1800):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"{' '.join(map(str, cmd))[:200]}\n{(r.stderr or r.stdout)[-1500:]}")
    return r.stdout


def _libs(dest):
    lib = dest / "assets" / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    for f in (NODE / "three" / "build" / "three.module.js", NODE / "three" / "build" / "three.core.js",
              NODE / "gsap" / "dist" / "gsap.min.js", ROOT / "hyperframes" / "lib" / "scenes3d.js",
              ROOT / "hyperframes" / "lib" / "composer3d.js"):
        shutil.copy(f, lib)


def render_scene(spec: dict, dur: float, out_mp4, workdir, seed: int) -> None:
    """Renders one scene's 3D world to a 1080x1920 clip of length `dur` seconds."""
    scale = float(V.get("render_scale", 0.667))
    rw, rh = int(W * scale) // 2 * 2, int(H * scale) // 2 * 2
    proj = workdir / f"scene3d_{seed:02d}"
    shutil.rmtree(proj, ignore_errors=True)
    _libs(proj)
    opts = json.dumps({"width": rw, "height": rh, "duration": round(dur, 3), "seed": seed * 7919 + 13, "spec": spec})
    (proj / "index.html").write_text(f"""<!doctype html>
<html><head><meta charset="utf-8">
<style>html,body{{margin:0;background:#000}}#root{{position:relative;width:{rw}px;height:{rh}px;overflow:hidden}}
#c{{position:absolute;inset:0;width:100%;height:100%}}</style>
<script type="importmap">{{"imports":{{"three":"./assets/lib/three.module.js"}}}}</script>
<script src="assets/lib/gsap.min.js"></script>
</head><body>
<div id="root" data-composition-id="scene3d" data-start="0" data-duration="{dur:.3f}" data-width="{rw}" data-height="{rh}">
  <canvas id="c" width="{rw}" height="{rh}"></canvas>
</div>
<script>
  window.__hf = window.__hf || {{}}; window.__hf.buildReady = window.__hf.buildReady || {{}};
  window.__hf.buildReady.scene3d = new Promise((r) => (window.__scene3dReady = r));
  let lastT = 0;
  window.addEventListener("hf-seek", (e) => {{ lastT = e.detail.time; if (window.__renderAt) window.__renderAt(lastT); }});
  const tl = gsap.timeline({{ paused: true }}); tl.to({{}}, {{ duration: {dur:.3f} }}, 0);
  window.__timelines = window.__timelines || {{}}; window.__timelines["scene3d"] = tl;
</script>
<script type="module">
  import {{ buildScene }} from "./assets/lib/composer3d.js";
  const renderAt = buildScene(document.getElementById("c"), {opts});
  window.__renderAt = renderAt; renderAt(lastT); window.__scene3dReady();
</script>
</body></html>""", encoding="utf-8")
    raw = proj / "raw.mp4"
    _run([HF_BIN, "render", "--output", raw, "--quality", "looks", "--fps", FPS], cwd=proj)
    _run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-vf", f"scale={W}:{H}:flags=lanczos,setsar=1,fps={FPS}",
          "-t", f"{dur:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", out_mp4])
    shutil.rmtree(proj, ignore_errors=True)


def clip_lengths(durations: list[float], T: float) -> list[float]:
    """Each clip gets extra time so neighbouring scenes overlap by T during the transition."""
    n = len(durations)
    if n == 1:
        return list(durations)
    return [d + (T / 2 if i in (0, n - 1) else T) for i, d in enumerate(durations)]


def join_with_transitions(clip_files: list, durations: list[float], transitions: list[str], T: float, out_mp4) -> None:
    """Stitches scene clips with a different FFmpeg xfade transition at each cut (total length = sum(durations))."""
    if len(clip_files) == 1:
        shutil.copy(clip_files[0], out_mp4)
        return
    inputs, parts = [], []
    for i, f in enumerate(clip_files):
        inputs += ["-i", str(f)]
        parts.append(f"[{i}:v]settb=AVTB,fps={FPS},format=yuv420p,setsar=1[s{i}]")
    prev, boundary = "s0", 0.0
    for k in range(1, len(clip_files)):
        boundary += durations[k - 1]
        tr = transitions[k] if k < len(transitions) else "fade"
        label = f"x{k}"
        parts.append(f"[{prev}][s{k}]xfade=transition={tr}:duration={T:.3f}:offset={boundary - T / 2:.3f}[{label}]")
        prev = label
    _run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(parts), "-map", f"[{prev}]",
          "-t", f"{sum(durations):.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
          str(out_mp4)])
    log(f"Joined {len(clip_files)} scenes with transitions: {', '.join(transitions[1:])}")


def build_visual_track(scenes: list[dict], durations: list[float], clips: list, workdir, seed: int = 1):
    """Every scene → its own clip (3D world, or stock/gradient as a backup) → one video with transitions.
    Returns (visual_mp4_path, boundaries_in_seconds)."""
    from concurrent.futures import ThreadPoolExecutor
    from .hf_render import prep_gradient, prep_stock

    mode = V.get("visual_mode", "3d")            # 3d = every scene 3D; mixed = 3D only where the writer asked; stock
    T = float(V.get("transition_seconds", 0.45))
    specs = sanitize(scenes, seed)
    lengths = clip_lengths(durations, T)
    files = [workdir / f"shot{i:02d}.mp4" for i in range(len(scenes))]
    kinds = []

    def want_3d(i):
        if mode == "3d":
            return True
        if mode == "mixed":
            return scenes[i].get("visual_type") == "3d" or bool(scenes[i].get("scene3d")) or not clips[i]
        return False

    def make(i):
        if want_3d(i):
            try:
                render_scene(specs[i], lengths[i], files[i], workdir, seed=seed * 100 + i + 1)
                return "3d"
            except Exception as e:
                log(f"Scene {i + 1}: 3D render failed ({str(e)[:300]}) → backup visual")
        if clips[i]:
            prep_stock(clips[i], lengths[i], files[i])
            return "stock"
        prep_gradient(lengths[i], files[i], seed=i)
        return "gradient"

    log(f"Building {len(scenes)} scenes ({mode} mode)…")
    with ThreadPoolExecutor(max(1, int(V.get("render_workers", 2)))) as ex:
        kinds = list(ex.map(make, range(len(scenes))))
    log("Scenes: " + ", ".join(f"{i + 1}:{k}/{specs[i].get('world') or specs[i].get('preset')}" for i, k in enumerate(kinds)))

    visual = workdir / "visual.mp4"
    join_with_transitions(files, durations, [sc.get("transition", "fade") for sc in scenes], T, visual)
    for f in files:
        f.unlink(missing_ok=True)
    boundaries, t = [], 0.0
    for d in durations[:-1]:
        t += d
        boundaries.append(round(t, 3))
    (workdir / "scenes3d.json").write_text(json.dumps(specs, indent=1), encoding="utf-8")
    return visual, boundaries

"""Turns each script scene into its own animated Three.js world, rendered with HyperFrames, and joins
the scenes with transitions.

The writer plans a small "scene3d" spec per scene (world, particles, camera move, objects, character).
sanitize() makes any spec safe and complete (and invents one from the line's words if it's missing),
render_scene() renders it, and join_with_transitions() stitches all scenes with FFmpeg xfade.
"""
import json
import math
import random
import re
import shutil
import subprocess
from pathlib import Path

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
           "magnifier", "cube", "sphere", "ring", "pyramid", "label", "character", "model"]
PRESETS = ["planet", "atom", "dna", "molecule", "galaxy", "blackhole"]
ANIMS = ["pop_in", "fly_in_left", "fly_in_right", "drop_in", "grow", "spin", "bob", "float", "pulse", "orbit", "wobble", "none"]
CAMERAS = ["dolly_in", "dolly_out", "orbit", "pan_left", "pan_right", "rise", "crane_down", "shake"]
ACTIONS = ["explain", "wave", "point", "walk", "jump", "think", "surprised", "idle"]
PARTICLES = ["none", "stars", "dust", "rain", "snow", "bubbles", "sparks", "fireflies"]
GROUNDS = ["none", "grid", "water", "grass", "sand", "floor", "snow"]
TRANSITIONS = ["fade", "slideup", "slideleft", "zoomin", "circleopen", "smoothup", "wipeleft", "radial", "dissolve",
               "coverup", "revealleft", "fadewhite", "squeezev", "diagtl", "hlwind", "whip"]
# "whip" = a fast whip-pan: the next scene slides in sideways with heavy horizontal motion blur.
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



# ── custom models designed by the writer (built from simple parts by composer3d.js) ──
SHAPES = ["box", "cylinder", "cone", "sphere", "hemisphere", "torus", "ring", "plane", "capsule", "flow", "glow"]
PART_ANIMS = ["none", "spin", "spin_x", "bob", "pulse", "glow", "blink"]
MAX_PARTS, MAX_MESHES = 60, 700


def _vec(v, lo=-20, hi=20, n=3, default=0.0):
    v = v if isinstance(v, (list, tuple)) else []
    return [_num(v[i] if i < len(v) else None, lo, hi, default) for i in range(n)]


def clean_model(raw) -> dict | None:
    """Makes a writer-designed model safe: known shapes only, sane sizes, capped part/repeat counts."""
    if not isinstance(raw, dict) or not isinstance(raw.get("parts"), list):
        return None
    parts, meshes = [], 0
    for p in raw["parts"][:MAX_PARTS]:
        if not isinstance(p, dict):
            continue
        shape = _pick(p.get("shape"), SHAPES, None)
        if not shape:
            continue
        q = {"shape": shape}
        if shape == "flow":
            q.update(**{"from": _vec(p.get("from")), "to": _vec(p.get("to"), default=1.0),
                        "curve": _num(p.get("curve"), -10, 10, 0.6), "count": int(_num(p.get("count"), 4, 80, 24)),
                        "speed": _num(p.get("speed"), 0.05, 3, 0.6), "size": [_num((p.get("size") or [0.07])[0], 0.01, 1, 0.07)]})
        else:
            q["pos"] = _vec(p.get("pos"))
            q["size"] = [_num(x, 0.001, 30, 1) for x in (p.get("size") or [1])[:3]]
            if shape != "glow":
                q["rot"] = _vec(p.get("rot"), -360, 360)
                if p.get("arc") is not None:
                    q["arc"] = _num(p.get("arc"), 1, 360, 360)
                if p.get("scale") is not None:
                    q["scale"] = _vec(p.get("scale"), 0.05, 10, default=1.0)
                if p.get("open"):
                    q["open"] = True
                for k, lo, hi in (("metal", 0, 1), ("rough", 0, 1)):
                    if p.get(k) is not None:
                        q[k] = _num(p.get(k), lo, hi, 0.5)
                if p.get("emissive"):
                    q["emissive"] = _hex(p.get("emissive")) or True
                q["anim"] = _pick(p.get("anim"), PART_ANIMS, "none")
                if p.get("speed") is not None:
                    q["speed"] = _num(p.get("speed"), -10, 10, 1.5)
        if p.get("opacity") is not None:
            q["opacity"] = _num(p.get("opacity"), 0.05, 1, 1)
        if _hex(p.get("color")):
            q["color"] = _hex(p["color"])
        n = 1
        arr = p.get("array")
        if isinstance(arr, dict) and shape not in ("flow", "glow"):
            a = {"count": int(_num(arr.get("count"), 1, 120, 1))}
            if arr.get("radius") is not None:
                a.update(radius=_num(arr.get("radius"), 0.01, 30, 1), arc=_num(arr.get("arc"), 1, 360, 360),
                         squash=_num(arr.get("squash"), 0.1, 3, 1))
                if arr.get("face_center") is False:
                    a["face_center"] = False
            else:
                a["step"] = _vec(arr.get("step"), -5, 5, default=0.0)
            q["array"] = a
            n = a["count"]
        if meshes + n > MAX_MESHES:
            break
        meshes += n
        parts.append(q)
    if not parts:
        return None
    return {"parts": parts, "spin": _num(raw.get("spin"), -3, 3, 0)}


def clean_models(raw) -> dict:
    out = {}
    if isinstance(raw, dict):
        for name, m in list(raw.items())[:6]:
            cm = clean_model(m)
            if cm:
                out[str(name).strip().lower()[:40]] = cm
    return out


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
    big = 1.25 if o["type"] in ("model", "earth", "sun", "moon", "planet", "brain", "cell", "virus", "sphere", "cloud", "city", "mountain", "chart") else 1.0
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
            cap = (1.6 if o["type"] == "model" else 1.4) if others == 1 else (1.15 if not placed or all(q["type"] in ("character", "label") for q in objs[:objs.index(o)]) else 0.85)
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


def sanitize(scenes: list[dict], seed: int = 1, models: dict | None = None) -> list[dict]:
    """Returns one safe, complete spec per scene; also fixes transition/sfx fields on the scenes."""
    rnd = random.Random(seed)
    models = clean_models(models)
    specs, prev_world = [], None
    for i, sc in enumerate(scenes):
        raw = sc.get("scene3d") if isinstance(sc.get("scene3d"), dict) else {}
        spec = {}
        preset = _pick(raw.get("preset"), PRESETS, None)
        if not raw and sc.get("visual_type") == "3d":
            preset = _pick(sc.get("model"), PRESETS, None)
        world = _pick(raw.get("world"), WORLDS, None)
        if not world:
            world = prev_world or rnd.choice(WORLDS)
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
            typ = _pick(o.get("type"), OBJECTS, None)
            mdef = None
            if typ == "model" or (typ is None and str(o.get("name") or o.get("type", "")).strip().lower() in models):
                name = str(o.get("name") or o.get("type") or "").strip().lower()
                mdef = models.get(name) or clean_model(o)          # by name, or parts given inline
                typ = "model" if mdef else _guess_object(name)
            typ = typ or _guess_object(str(o.get("type", "")))
            item = {"type": typ, "x": _num(o.get("x"), -1, 1, 0), "y": _num(o.get("y"), -1, 1, 0.15),
                    "z": _num(o.get("z"), -1, 1, 0), "scale": _num(o.get("scale"), 0.3, 2.2, 1),
                    "anim": _pick(o.get("anim"), ANIMS, "pop_in")}
            if mdef:
                item["def"] = mdef
                item["tilt"] = _num(o.get("tilt"), -90, 90, 0)
                item["turn"] = _num(o.get("turn"), -180, 180, 0)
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
        if not raw.get("ground") and any(o["type"] == "model" and abs(o.get("tilt", 0)) >= 25 for o in objs):
            spec["ground"] = "none"           # looking down from above: no horizon, so the model doesn't "float"
        _spread(objs)
        solo = [o for o in objs if o["type"] not in ("label", "character")]
        if len(solo) == 1 and not any(o["type"] == "character" for o in objs) and solo[0]["type"] not in GROUNDED:
            has_label = any(o["type"] == "label" for o in objs)
            solo[0]["x"], solo[0]["y"] = 0.0, (-0.05 if has_label else 0.2)   # alone on screen → centre stage
            if solo[0]["type"] == "model":
                solo[0]["y"] = -0.15 if has_label else 0.0
                solo[0]["scale"] = max(1.5, min(1.9, float(solo[0].get("scale", 1.6)) + 0.3))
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


def shot_cuts(durations: list[float], T: float) -> tuple[list[list[float]], list[list[float]]]:
    """The 2-second rule: a line on screen longer than `split_over_seconds` gets extra camera angles so no
    single shot lasts much over `max_shot_seconds`. Returns (cut times inside each clip, the same in the
    final video's time)."""
    longest, split_over = float(V.get("max_shot_seconds", 2.2)), float(V.get("split_over_seconds", 2.5))
    local, glob, start = [], [], 0.0
    for i, d in enumerate(durations):
        cuts = []
        if d > split_over:
            n = min(3, math.ceil(d / longest))
            cuts = [round(d * k / n, 3) for k in range(1, n)]
        lead = 0.0 if i == 0 else T / 2           # each clip starts T/2 early to overlap the transition
        local.append([round(c + lead, 3) for c in cuts])
        glob.append([round(start + c, 3) for c in cuts])
        start += d
    return local, glob


def grade_filter() -> str:
    """Gentle finishing grade: a touch more contrast, warm highlights, cool shadows."""
    g = V.get("grade") or {}
    if g.get("enabled", True) is False:
        return "null"
    c, w, cool = float(g.get("contrast", 1.05)), float(g.get("warm_highlights", 0.04)), float(g.get("cool_shadows", 0.04))
    return (f"eq=contrast={c:.3f},colorbalance=rs={-cool:.3f}:bs={cool:.3f}:rh={w:.3f}:bh={-w * 0.75:.3f}")


def clip_lengths(durations: list[float], T: float) -> list[float]:
    """Each clip gets extra time so neighbouring scenes overlap by T during the transition."""
    n = len(durations)
    if n == 1:
        return list(durations)
    return [d + (T / 2 if i in (0, n - 1) else T) for i, d in enumerate(durations)]


def join_with_transitions(clip_files: list, durations: list[float], transitions: list[str], T: float, out_mp4) -> None:
    """Stitches scene clips with a different FFmpeg xfade transition at each cut (total length = sum(durations))."""
    inputs, parts = [], []
    for i, f in enumerate(clip_files):
        inputs += ["-i", str(f)]
        parts.append(f"[{i}:v]settb=AVTB,fps={FPS},format=yuv420p,setsar=1[s{i}]")
    prev, boundary, whips = "s0", 0.0, []
    for k in range(1, len(clip_files)):
        boundary += durations[k - 1]
        tr = transitions[k] if k < len(transitions) else "fade"
        label = f"x{k}"
        if tr == "whip":       # fast sideways slide; the motion blur is added below
            parts.append(f"[{prev}][s{k}]xfade=transition=slideleft:duration={T * 0.6:.3f}:"
                         f"offset={boundary - T * 0.3:.3f}[{label}]")
            whips.append((boundary - T * 0.3, boundary + T * 0.3))
        else:
            parts.append(f"[{prev}][s{k}]xfade=transition={tr}:duration={T:.3f}:offset={boundary - T / 2:.3f}[{label}]")
        prev = label
    post = [grade_filter()]
    for a, b in whips:         # horizontal motion blur only while the whip is happening
        post.append(f"avgblur=sizeX=42:sizeY=1:enable='between(t,{a:.3f},{b:.3f})'")
    parts.append(f"[{prev}]{','.join(post)}[graded]")
    prev = "graded"
    _run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(parts), "-map", f"[{prev}]",
          "-t", f"{sum(durations):.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
          str(out_mp4)])
    log(f"Joined {len(clip_files)} scenes with transitions: {', '.join(transitions[1:])}")


SIMPLER = ("Rendering this scene took too long (it timed out). Rewrite it LIGHTER so it renders fast: fewer "
           "objects and particles, no glass or see-through materials, no smoke volumes, simpler materials and "
           "a shorter camera move — but keep the SAME place, the same real models, the same action on the same "
           "words and the same labels. Do not change the shared code.")


def _simpler_same_scene(plan, i, lengths, files, workdir, A, sid, left) -> bool:
    """A scene that timed out gets a lighter version of the SAME scene (never a different, generic world)."""
    log(f"Scene {i + 1}: asking the director for a lighter version of the same scene")
    from . import director
    from . import blender_scene as bs
    try:
        fixed = director.fix(plan, {i: SIMPLER})
        trial = dict(plan)
        trial["scenes"] = [dict(s) for s in plan["scenes"]]
        trial["scenes"][i]["code"] = fixed["scenes"][i].get("code", plan["scenes"][i].get("code", ""))
        if bs.check(director.full_code(trial, i), lengths[i], workdir, A(i), sid(i)):
            return False
        ok = bs.render_scene(director.full_code(trial, i), lengths[i], files[i], workdir, A(i), sid(i),
                             int(max(180, left - 60)), "fast")
        if ok:
            plan["scenes"][i]["code"] = trial["scenes"][i]["code"]
            log(f"Scene {i + 1}: the lighter version rendered")
        return ok
    except Exception as e:
        log(f"Scene {i + 1}: lighter version failed ({str(e)[:150]})")
        return False


def _verify_art_fixes(plan, scenes, new_previews, notes, refs, ref_images, previews, est, previews_for,
                      lengths, workdir, A, sid):
    """The art reviewer's fixes are checked on the NEW test frames (not taken on its word). Scenes where the
    problem is still visible get one more, focused fix; that version is kept only if it builds."""
    from . import director
    from . import blender_scene as bs
    if not new_previews or not CFG.get("blender", {}).get("verify_fixes", True):
        return plan
    try:
        still = director.verify_fixes(scenes, plan, new_previews, notes)
    except Exception as e:
        log(f"Fix check skipped ({str(e)[:150]})")
        return plan
    ok = [i for i in new_previews if i not in still]
    log(f"Fix check: {len(ok)} of {len(new_previews)} fixed scene(s) really show the fix"
        + (" — still wrong: " + "; ".join(f"scene {i + 1}: {w}" for i, w in still.items())[:400] if still else ""))
    if not still:
        return plan
    try:
        again = director.review(plan, scenes, {i: new_previews[i] for i in still}, refs, ref_images, {}, focus=still)
        changed = [i for i in again.pop("_changed", []) if i in still]
        again.pop("_notes", None)
        trial = dict(plan)
        trial["scenes"] = [dict(s) for s in plan["scenes"]]
        for i in changed:
            trial["scenes"][i] = again["scenes"][i]
            if bs.check(director.full_code(trial, i), lengths[i], workdir, A(i), sid(i)):
                trial["scenes"][i] = plan["scenes"][i]       # broke it: keep the previous version
            else:
                log(f"Scene {i + 1}: second fix applied")
        p3, e3 = previews_for([i for i in changed if trial["scenes"][i] is not plan["scenes"][i]])
        previews.update(p3)
        est.update(e3)
        return trial
    except Exception as e:
        log(f"Second fix skipped ({str(e)[:150]})")
        return plan


SCENE_CHECK_SYSTEM = """You check the rendered scenes of a short explainer reel before they are joined. You are strict
and judge like a normal viewer on a phone."""


def _exposure_fix(png: Path) -> float:
    """Stops of exposure to add so the middle of the frame (where the subject is) is neither murky nor washed
    out. 0 when it's already fine or can't be measured."""
    try:
        from PIL import Image
        im = Image.open(png).convert("L")
        w, h = im.size
        crop = im.crop((int(w * 0.15), int(h * 0.2), int(w * 0.85), int(h * 0.75))).resize((64, 96))
        px = list(crop.getdata())
        mean = sum(px) / len(px) / 255.0
    except Exception:
        return 0.0
    if 0.30 <= mean <= 0.75:
        return 0.0
    target = 0.45 if mean < 0.30 else 0.62
    return round(max(-1.5, min(2.5, 0.85 * math.log2(target / max(0.02, mean)))), 2)


def _scene_sheet(files, lengths, idx, dest) -> dict[int, str]:
    """3 frames of each rendered scene on one sheet (scene number on each block); → {scene: middle frame png}."""
    import subprocess
    from PIL import Image, ImageDraw, ImageFont
    blocks, mids = [], {}
    for i in idx:
        tiles = []
        for k, f in enumerate((0.15, 0.5, 0.9)):
            png = Path(dest).parent / f"chk_{i}_{k}.png"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{lengths[i] * f:.2f}", "-i", str(files[i]),
                            "-frames:v", "1", "-vf", "scale=180:320", str(png)], check=True)
            tiles.append(Image.open(png).convert("RGB"))
            if k == 1:
                mids[i] = str(png)
            else:
                png.unlink(missing_ok=True)
        blocks.append((i, tiles))
    per_row = 2
    rows = (len(blocks) + per_row - 1) // per_row
    sheet = Image.new("RGB", (per_row * 3 * 182 + 10, rows * 350), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
    except OSError:
        font = ImageFont.load_default()
    for b, (i, tiles) in enumerate(blocks):
        x0, y0 = (b % per_row) * (3 * 182 + 10), (b // per_row) * 350
        for k, im in enumerate(tiles):
            sheet.paste(im, (x0 + k * 182, y0 + 26))
        d.text((x0 + 4, y0 + 2), f"SCENE {i + 1}", font=font, fill=(200, 0, 0))
    sheet.save(dest, "JPEG", quality=85)
    return mids


def _recheck_scenes(plan, scenes, files, lengths, done, workdir, refs, ref_images, A, sid, time_left) -> None:
    """Claude looks at 3 frames of every rendered scene next to its narration. Scenes that look wrong (don't show
    what's said, near-empty or black, the named thing tiny, a person cut off, a fake-looking real thing) are
    fixed by the director and rendered again ONCE in the time kept back for this; a failed redo keeps the old clip."""
    from . import blender_scene as bs, director
    from .llm import ask_json
    try:
        from .llm import set_step
        set_step("director-verify")
    except ImportError:
        pass
    idx = [i for i, ok in enumerate(done) if ok]
    sheet = Path(workdir) / "scene_check.jpg"
    mids = _scene_sheet(files, lengths, idx, sheet)
    lines = "\n".join(f"SCENE {i + 1}: voice says \"{scenes[i].get('text', '')}\" — planned shot: "
                      f"{str((plan.get('scenes') or [{}] * (i + 1))[i].get('shot', ''))[:200]}" for i in idx)
    out = ask_json(SCENE_CHECK_SYSTEM, f"""{lines}

scene_check.jpg shows 3 frames (start, middle, end) of each scene, labelled SCENE n.
A scene is BAD if: it doesn't clearly show what the voice says; a frame is black, empty or nearly empty; the thing
the voice names is tiny (well under a third of the frame height) or missing; a person is cut off at the head or is a
sliver at the edge; a real thing looks fake (boxes, plain shapes, a flat coloured panel pretending to be ice/film/
water); it's a different world from the story. Minor style issues are NOT bad.
OUTPUT JSON ONLY: {{"bad": [{{"scene": 3, "problem": "what is wrong, and what the frame should show instead"}}]}}""",
                   max_tokens=2000, images=[str(sheet)])
    bad = {int(b["scene"]) - 1: str(b.get("problem", ""))[:400] for b in (out.get("bad") or [])
           if isinstance(b, dict) and str(b.get("scene", "")).isdigit() and int(b["scene"]) - 1 in idx}
    if not bad:
        log(f"Scene check: all {len(idx)} rendered scene(s) look right")
        return
    log("Scene check: re-making " + "; ".join(f"scene {i + 1}: {p[:120]}" for i, p in bad.items()))
    again = director.review(plan, scenes, {i: mids[i] for i in bad}, refs, ref_images, {}, focus=bad)
    changed = [i for i in again.pop("_changed", []) if i in bad]
    again.pop("_notes", None)
    for i in sorted(changed, key=lambda i: -len(bad[i])):
        left = time_left()
        if left < 150:
            log(f"Scene check: no time left to re-make scene {i + 1} (kept the first version)")
            continue
        trial = dict(plan)
        trial["scenes"] = [dict(s) for s in plan["scenes"]]
        trial["scenes"][i] = again["scenes"][i]
        code = director.full_code(trial, i)
        err = bs.check(code, lengths[i], workdir, A(i), sid(i))
        if err:                                       # the error goes back to the director for one fix
            try:
                trial = director.fix(trial, {i: err})
                code = director.full_code(trial, i)
                err = bs.check(code, lengths[i], workdir, A(i), sid(i))
            except Exception as e:
                err = err or str(e)
        if err:
            log(f"Scene {i + 1}: the re-made version didn't build ({str(err).strip().splitlines()[-1][:150]}) "
                f"→ kept the first version")
            continue
        tmp = Path(files[i]).with_name(f"redo_{Path(files[i]).name}")
        if bs.render_scene(code, lengths[i], tmp, workdir, A(i), sid(i), int(max(150, left - 30)), "fast"):
            tmp.replace(files[i])
            plan["scenes"][i] = trial["scenes"][i]
            log(f"Scene {i + 1}: re-made")
        else:
            tmp.unlink(missing_ok=True)
            log(f"Scene {i + 1}: re-make didn't finish in time (kept the first version)")


def _check_showable(refs: list[dict], ready: dict, script: dict) -> None:
    """Only make topics the system can show: every MAIN thing needs a real model or is a pure effect. People and
    hands are the exception (the camera can be their eyes, or they stay just off-frame)."""
    if not CFG.get("models3d", {}).get("require_main", True):
        return
    shown_by_effect = {"fire_trail", "glow_trail", "tail", "flow", "light_rays", "lightning", "flame", "smoke",
                       "steam", "splash", "drops", "sparks"}
    missing = [it["key"] for it in refs
               if it.get("main") and not it.get("pure_effect") and it.get("use") in ("reference", "texture")
               and not (set(it.get("effects") or []) & shown_by_effect)      # its effect alone can show it
               and it["key"] not in ready and not it.get("moves_body") and it.get("category") != "people"
               and not re.search(r"person|people|hand|man|woman|child|viewer|eye", it["key"])]
    if missing:
        from .writer import SkipReel
        raise SkipReel(f"Can't show this topic well: no real model for its main thing(s) {', '.join(missing)}",
                       (script or {}).get("topic", ""))


def _blender_pass(script, scenes, lengths, files, workdir, seed, cuts=None) -> list[bool]:
    """Renders as many scenes as possible in Blender; returns which ones succeeded.
    references → director (models from the photos) → build check + fix → preview stills → art review →
    render with a fair time budget (fast mode instead of giving up)."""
    import time
    from . import blender_scene as bs, director
    done = [False] * len(scenes)
    if not script or not bs.available():
        if V.get("engine", "blender") == "blender":
            log("Blender not available here → Three.js scenes")
        return done
    B = CFG.get("blender", {})
    t_start, budget = time.time(), float(B.get("time_budget_min", 60)) * 60
    n = len(scenes)
    sid = lambda i: seed * 100 + i + 1          # noqa: E731

    # 1) reference photos
    refs, ref_images, photos = [], [], {}
    if CFG.get("references", {}).get("enabled", True) and not script.get("blender_plan"):
        try:
            from . import references
            refs = references.fetch(references.cast(script, scenes), workdir)
            ref_images = references.images_for_director(refs)
            photos = references.photos_for_kit(refs)
        except Exception as e:
            log(f"Reference photos unavailable ({str(e)[:200]}); modelling from knowledge")

    # 1b) ready-made models: real downloaded ones (Sketchfab, no-credit licences) or Sculta-built
    ready, ready_text = {}, ""
    if refs and CFG.get("models3d", {}).get("enabled", True):
        try:
            from . import models3d
            ready = models3d.find(refs, workdir)
            ready_text = models3d.for_director(ready, refs)
            models3d.cleanup_cache()
        except Exception as e:
            log(f"Ready-made models unavailable ({str(e)[:200]}); the director builds the objects")
        else:
            _check_showable(refs, ready, script)

    # 2) director
    try:
        plan = script.get("blender_plan") or director.plan(script, scenes, lengths, refs, ref_images, cuts, ready_text)
    except Exception as e:
        log(f"Director failed ({str(e)[:300]}) → Three.js scenes")
        return done
    for i, sc_ in enumerate(plan.get("scenes") or []):
        if sc_.get("shot"):
            log(f"Shot {i + 1}: {str(sc_['shot'])[:160]}")
    assets = bs.fetch_assets(bs.auto_wanted(plan, plan.get("assets") or {}))
    assets["photos"] = photos
    assets.setdefault("models", {}).update({k: m["path"] for k, m in ready.items()})
    assets["model_faces"] = int(CFG.get("models3d", {}).get("model_faces", 150000))
    cuts = cuts or [[] for _ in range(n)]
    lite = {}                                   # scene → 1/2: same scene with lighter render settings (too slow)
    expo = {}                                   # scene → exposure correction measured from its preview
    A = lambda i: {**assets, "cuts": cuts[i], "lite": lite.get(i, 0),   # noqa: E731  (own cut times + weight)
                   "exposure": expo.get(i, 0.0)}

    # 3) build check + one fix round
    def check_all(idx):
        return {i: e for i in idx if (e := bs.check(director.full_code(plan, i), lengths[i], workdir, A(i), sid(i)))}
    errors = check_all(range(n))
    if errors:
        log(f"{len(errors)} Blender scene(s) had errors, asking the director to fix them…")
        for i, e in errors.items():
            log(f"  scene {i + 1}: {e[:200]}")
        try:
            plan = director.fix(plan, errors)
            errors = check_all(list(errors))
        except Exception as e:
            log(f"Director fix failed ({str(e)[:200]})")

    # 4) preview stills (also tell us how slow each scene is)
    def previews_for(idx):
        pv, est = {}, {}
        for i in idx:
            if i in errors:
                continue
            png, sec, err = bs.preview(director.full_code(plan, i), lengths[i], workdir, A(i), sid(i))
            if png:
                pv[i], est[i] = str(png), sec * bs.cost_factor("full") * lengths[i]
            else:
                errors[i] = err
        return pv, est
    previews, est = previews_for(range(n))
    # 4a) brightness: a preview that is too dark or washed out gets its exposure corrected, then is shown again
    for i in list(previews):
        e = _exposure_fix(Path(workdir) / f"still_{sid(i)}.png")
        if e:
            expo[i] = e
    if expo:
        p_, e_ = previews_for(list(expo))
        previews.update(p_)
        est.update(e_)
        log("Brightness corrected: " + ", ".join(f"scene {i + 1} ({v:+.1f} stops)" for i, v in sorted(expo.items())))
    # 4b) scene weight limit: a scene that would take longer than ~scene_max_min gets lighter settings
    #     (fewer lamps, thinner mist, simpler models and light paths) and is measured again, BEFORE rendering
    cap = float(B.get("scene_max_min", 22)) * 60
    for level in (1, 2):
        heavy = [i for i, t in est.items() if t > cap and lite.get(i, 0) < level]
        if not heavy:
            break
        for i in heavy:
            lite[i] = level
        p_, e_ = previews_for(heavy)
        previews.update(p_)
        est.update(e_)
    if lite:
        log("Lighter settings for slow scene(s): " + ", ".join(f"{i + 1} (level {lv}, now {est.get(i, 0) / 60:.0f} min)"
                                                                for i, lv in sorted(lite.items())))
    reserve = float(B.get("redo_reserve_min", 30)) * 60 if B.get("scene_check", True) else 0.0
    share = (budget - reserve) / max(1, n)
    slow = {i: t for i, t in est.items() if t > share * 1.2}
    log("Estimated render: " + ", ".join(f"{i + 1}:{t / 60:.1f}m" for i, t in sorted(est.items())))

    # 5) art review: Claude compares the test frames with the reference photos and fixes what's off
    if B.get("review", True) and previews and not script.get("blender_plan"):
        try:
            reviewed = director.review(plan, scenes, previews, refs, ref_images, slow)
            changed = reviewed.pop("_changed", [])
            if changed:
                trial = dict(reviewed)
                bad = {i: e for i in changed
                       if (e := bs.check(director.full_code(trial, i), lengths[i], workdir, A(i), sid(i)))}
                for i in bad:                       # keep the old (working) version of a scene the review broke
                    trial["scenes"][i] = plan["scenes"][i]
                if reviewed.get("shared") != plan.get("shared") and bad:
                    trial["shared"] = plan.get("shared")
                plan = trial
                log(f"Art review improved scene(s) {', '.join(str(i + 1) for i in changed if i not in bad)}"
                    + (f"; kept the old version of {', '.join(str(i + 1) for i in bad)}" if bad else ""))
                errors = {i: e for i, e in errors.items() if i not in changed or i in bad}
                p2, e2 = previews_for([i for i in changed if i not in bad])
                previews.update(p2)
                est.update(e2)
                plan = _verify_art_fixes(plan, scenes, p2, reviewed.get("_notes", ""), refs, ref_images,
                                         previews, est, previews_for, lengths, workdir, A, sid)
        except Exception as e:
            log(f"Art review skipped ({str(e)[:200]})")
    (workdir / "blender_scenes.json").write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    for i, e in errors.items():
        log(f"Scene {i + 1}: Blender still failing ({e[:200]}) → Three.js")

    # 6) render, sharing the remaining time fairly; too slow → fast mode, never give up on the story
    todo = [i for i in range(n) if i not in errors]
    main_budget = budget - reserve               # time kept back to re-make scenes that look wrong
    for k, i in enumerate(todo):
        left = main_budget - (time.time() - t_start)
        fair = left / max(1, len(todo) - k)
        full_t = est.get(i, lengths[i] * B.get("fps", 15) * float(B.get("est_sec_per_frame", 3.0)))
        fast_t = full_t * bs.cost_factor("fast") / bs.cost_factor("full")
        mode = "full" if full_t <= fair * 1.2 else "fast"
        if mode == "fast":
            log(f"Scene {i + 1}: would take {full_t / 60:.1f} min → fast mode")
        t_mode = full_t if mode == "full" else fast_t
        timeout = int(max(180, min(left, t_mode * 2.5 + 60)))
        ok = bs.render_scene(director.full_code(plan, i), lengths[i], files[i], workdir, A(i), sid(i), timeout, mode)
        if not ok and mode == "full":
            left = main_budget - (time.time() - t_start)
            log(f"Scene {i + 1}: retrying in fast mode")
            ok = bs.render_scene(director.full_code(plan, i), lengths[i], files[i], workdir, A(i), sid(i),
                                 int(max(180, min(left + 300, fast_t * 3 + 60))), "fast")
        if not ok and main_budget - (time.time() - t_start) > 240:
            ok = _simpler_same_scene(plan, i, lengths, files, workdir, A, sid, main_budget - (time.time() - t_start))
        done[i] = ok
    log(f"Blender rendered {sum(done)}/{n} scenes in {(time.time() - t_start) / 60:.1f} min")

    # 7) look at what was really rendered; re-make the scenes that look wrong, once
    if B.get("scene_check", True) and any(done):
        try:
            _recheck_scenes(plan, scenes, files, lengths, done, workdir, refs, ref_images, A, sid,
                            lambda: budget - (time.time() - t_start))
        except Exception as e:
            log(f"Scene check skipped ({str(e)[:200]})")
    return done


def build_visual_track(scenes: list[dict], durations: list[float], clips: list, workdir, seed: int = 1,
                       models: dict | None = None, script: dict | None = None):
    """Every scene → its own clip (3D world, or stock/gradient as a backup) → one video with transitions.
    Returns (visual_mp4_path, boundaries_in_seconds)."""
    from concurrent.futures import ThreadPoolExecutor
    from .hf_render import prep_gradient, prep_stock, prep_still

    mode = V.get("visual_mode", "3d")            # 3d = every scene 3D; mixed = 3D only where the writer asked; stock
    T = float(V.get("transition_seconds", 0.45))
    specs = sanitize(scenes, seed, models)
    lengths = clip_lengths(durations, T)
    files = [workdir / f"shot{i:02d}.mp4" for i in range(len(scenes))]
    kinds = []

    def want_3d(i):
        if mode == "3d":
            return True
        if mode == "mixed":
            return scenes[i].get("visual_type") == "3d" or bool(scenes[i].get("scene3d")) or not clips[i]
        return False

    blender_done = [False] * len(scenes)
    cuts_local, cuts_global = shot_cuts(durations, T)
    start = 0.0
    for i, (sc, d) in enumerate(zip(scenes, durations)):   # word@time in each clip's own time → actions on cue
        lead = 0.0 if i == 0 else T / 2
        sc["_beats"] = " ".join(f"{re.sub(r'[^A-Za-z0-9-]', '', w) or w}@{max(0.0, s - start + lead):.1f}"
                                for w, s in (sc.get("_words") or []))
        start += d
    drawn_2d = False
    if mode != "stock" and V.get("engine", "blender") == "2d":     # flat 2D animated explainer scenes
        from .scene2d import draw_pass
        blender_done = draw_pass(script or {}, scenes, lengths, files, workdir)
        drawn_2d = True
    elif mode != "stock" and V.get("engine", "blender") == "blender":
        blender_done = _blender_pass(script, scenes, lengths, files, workdir, seed, cuts_local)
        n_cuts = sum(len(c) for c, ok in zip(cuts_local, blender_done) if ok)
        if n_cuts:
            log(f"2-second rule: {n_cuts} extra camera angle(s) inside long scenes")
    for i, sc in enumerate(scenes):            # the sound designer puts a soft tick on each of these cuts
        sc["_cuts"] = cuts_global[i] if blender_done[i] and not drawn_2d else []

    def make(i):
        if blender_done[i]:
            return "2d" if drawn_2d else "blender"
        still = Path(workdir) / f"still_{seed * 100 + i + 1}.png"
        if still.exists():                     # a frame of this very scene, slowly pushed in
            try:
                prep_still(still, lengths[i], files[i])
                log(f"Scene {i + 1}: 3D render didn't finish → a still of the same scene")
                return "still"
            except Exception as e:
                log(f"Scene {i + 1}: still backup failed ({str(e)[:150]})")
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
    if not drawn_2d:                            # 2D scenes draw their own labels
        write_labels(workdir, durations, lengths, blender_done, T)
    return visual, boundaries


def write_labels(workdir, durations: list[float], lengths: list[float], done: list[bool], T: float) -> list[dict]:
    """The director's labels (scene time) → one list on the reel's timeline, drawn flat on top by the editor."""
    out = workdir / "labels.json"
    out.unlink(missing_ok=True)
    try:
        plan = json.loads((workdir / "blender_scenes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    labels, start = [], 0.0
    for i, (sc, d) in enumerate(zip(plan.get("scenes") or [], durations)):
        clip0 = start - (T / 2 if i else 0.0)                 # where this scene's clip starts in the reel
        for lb in (sc.get("labels") or [])[:1] if i < len(done) and done[i] else []:
            if not isinstance(lb, dict):
                continue
            try:
                at = max(0.0, float(lb.get("at", 0)))
                until = min(lengths[i], float(lb.get("until", at + 1.5)))
            except (TypeError, ValueError):
                continue
            text = str(lb.get("text") or "").strip()[:40]
            count = lb.get("count")
            if isinstance(count, (list, tuple)) and len(count) == 2:
                try:
                    count = [float(count[0]), float(count[1])]
                except (TypeError, ValueError):
                    count = None
            else:
                count = None
            if until - at < 0.4 or not (text or count):
                continue
            labels.append({"text": text, "count": count, "prefix": str(lb.get("prefix") or "")[:12],
                           "suffix": str(lb.get("suffix") or "")[:16],
                           "start": round(clip0 + at, 3), "end": round(clip0 + until, 3)})
        start += d
    labels.sort(key=lambda x: x["start"])
    for a, b in zip(labels, labels[1:]):                       # one at a time: the newer one replaces the older
        a["end"] = min(a["end"], b["start"])
    labels = [x for x in labels if x["end"] - x["start"] >= 0.35][: int(V.get("max_labels", 5))]
    if labels:
        out.write_text(json.dumps(labels, indent=1), encoding="utf-8")
        log(f"Labels: {len(labels)} on-screen label(s): " + ", ".join(
            (x["text"] or f"{x['count'][0]:g}→{x['count'][1]:g}{x['suffix']}") for x in labels)[:300])
    return labels

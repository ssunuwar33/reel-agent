"""2D animated explainer scenes: Claude draws each scene as an SVG illustration and animates it with GSAP
(hyperframes/lib/kit2d.js), HyperFrames renders it to a clip. Invisible things (air, cold, heat, flow) are easy
to show in 2D, every action lands on its spoken word, and a scene renders in seconds instead of an hour.

Same contract as the Blender pass: fills `files[i]` with a clip of `lengths[i]` seconds and returns done[i].
After rendering, Claude checks 3 frames of every scene against its line and the wrong ones are redrawn once.
"""
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import CFG, ROOT, log

V = CFG["video"]
W, H = V["width"], V["height"]
D2 = V.get("2d", {}) or {}

PALETTE = {"ink": "#23303b", "paper": "#f4efe6", "sky": "#bfe0f2", "ice": "#d6f1ff", "water": "#5aa9e6",
           "cold": "#7cc8ff", "hot": "#ff8a3d", "red": "#e63946", "green": "#2a9d8f", "yellow": "#ffd84a",
           "wood": "#c98b55", "steel": "#9aa7b1", "skin": ["#f1c9a5", "#c68a62", "#8d5a3b"]}

SYSTEM = """You are the art director and animator of a hugely popular explainer channel in a clean, flat 2D
style (think Kurzgesagt meets a children's science book): simple but RECOGNISABLE drawings of real things,
thick dark outlines, flat colours with one soft shadow tone, clear motion. You draw in SVG and animate with GSAP.
Viewers understand every scene in one second with the sound off."""

KIT = """CANVAS: one SVG, viewBox 0 0 1080 1920 (portrait phone). Your markup goes inside <g id="cam">, so
K.zoom() can push in. Effects created by K.* appear on top automatically.
SAFE ZONE: the title covers y 280-480 and the captions cover y 1280-1460. The SUBJECT, its action, labels,
ticks and everything that moves stay inside y 500-1240 and x 90-990 AT ALL TIMES (also after a move or zoom);
centre the subject around y 870. Labels go at y 540-1200 where they don't cover the subject. Background and
ground can fill the whole canvas.
STYLE (same for every scene, so the reel looks like one film):
- Full-bleed background first (<rect width="1080" height="1920" fill=...>): a simple setting that fits
  (kitchen wall + counter, road + sky, room, outdoors), in soft mid tones; never pure white or black.
- Outlines: stroke="#23303b", stroke-width 8-10 (thinner 4-5 for small details), stroke-linejoin="round".
- Colours (use these): ink #23303b, paper #f4efe6, sky #bfe0f2, ice #d6f1ff, water #5aa9e6, cold #7cc8ff,
  hot #ff8a3d, red #e63946, green #2a9d8f, yellow #ffd84a, wood #c98b55, steel #9aa7b1; skin tones #f1c9a5,
  #c68a62, #8d5a3b. One darker shade of an object's colour for its shadow side.
- DRAW REAL THINGS RECOGNISABLY: the right silhouette and 3-6 telling details (a cooler: box with rounded
  corners, white lid, side handles; an ice tray: grid of cube wells; a car: body, windows, wheels with hubs,
  lights). Big: the thing the voice talks about is 40-70% of the canvas width. People: simple friendly figures
  (round head, body, arms, legs; clothes in flat colours), never a stick figure.
- INVISIBLE THINGS MUST BE VISIBLE: air = white bubbles or white curved streaks, cold = light-blue wavy lines
  (K.waves color #7cc8ff), heat = orange wavy lines (#ff8a3d), water flow = blue dots on a path (K.flow),
  pressure = arrows (K.arrow), "inside" = a cutaway (draw the container with its front cut away, showing the
  inside in a lighter tone).
- Text: at most ONE short label per scene (K.label, 1-3 words) — the captions already say the words.
- Give every element you animate an id (unique across the reel: prefix with the scene number, s3_tray).
ANIMATION (JavaScript; `tl` is the scene's GSAP timeline, `K` the kit; times in SECONDS from the scene start):
  K.pop(sel, t)  K.fadeIn(sel, t)  K.fadeOut(sel, t)  K.slideIn(sel, t, "left|right|up|down")  K.drop(sel, t)
  K.move(sel, t, dx, dy, dur)  K.moveTo(sel, t, x, y, dur)  K.turn(sel, t, deg, dur, origin)  K.spin(sel, t0, t1, turns)
  K.shake(sel, t)  K.pulse(sel, t)  K.squash(sel, t)  K.grow(sel, t0, t1, "up|down|left|right")  K.color(sel, t, fill)
  K.draw(pathSel, t, dur)  (a line draws itself)        K.zoom(t, k, cx, cy, dur)  (camera push-in to a point)
  K.flow(pathSel, t0, t1, {n, r, color})  dots flowing along a path (give the path fill="none" stroke="none")
  K.bubbles(t0, t1, {x, y, w, h, n, r})   bubbles rising in an area
  K.waves(t0, t1, {x, y, n, color, dir})   wavy lines drifting (cold / heat / smell / sound)
  K.sparkle(t, {x, y, color})   K.arrow(t, x1, y1, x2, y2, {color})   K.label(t, "Text", x, y, {until})
  K.count(textSel, t0, t1, from, to, {suffix})   K.cross(t, x, y)   K.tick(t, x, y)
  Plain GSAP works too: tl.to("#s2_lid", {rotation: -70, transformOrigin: "0% 100%", duration: 0.5}, 1.2).
  Transforms on SVG elements: for a pivot in CANVAS coordinates use svgOrigin: "x y" (e.g. a lid hinged at its
  back-left corner: svgOrigin: "280 770"); transformOrigin: "50% 50%" is relative to the element itself.
  Don't put a label where it hides the subject.
RULES FOR MOTION:
- SOMETHING MOVES IN EVERY SECOND. The action the line describes happens ON its word (use the beats:
  word@seconds) — the lid opens at "open@1.4", water pours at "pour@0.8". Nothing important before its word.
- Show the PROCESS, not just objects: before → action → after. A short scene (2-3 s) = one clear action.
- Every scene starts already drawn (no empty first frame) and the subject is visible all the time.
- A gentle K.zoom or slow move in long scenes keeps it alive.
- Vary the composition between scenes (close-up, cutaway, side view, top view), same style and colours."""


def _beats_text(sc: dict) -> str:
    return str(sc.get("_beats") or "")


def plan(script: dict, scenes: list[dict], lengths: list[float]) -> list[dict]:
    """→ [{"svg": "...", "js": "..."}] per scene, in two batches so each answer stays a good size."""
    from .llm import ask_json, set_step
    out: list[dict] = [{} for _ in scenes]
    idx = list(range(len(scenes)))
    batches = [idx[: (len(idx) + 1) // 2], idx[(len(idx) + 1) // 2:]] if len(idx) > 4 else [idx]
    story = "\n".join(f"{i + 1}. {s.get('text', '')}" for i, s in enumerate(scenes))
    for b in [b for b in batches if b]:
        rows = "\n".join(f"SCENE {i + 1} ({lengths[i]:.1f} s): \"{scenes[i].get('text', '')}\"\n  beats: {_beats_text(scenes[i])}"
                         for i in b)
        prompt = f"""{KIT}

TOPIC: {script.get('topic') or script.get('title', '')}
THE WHOLE STORY (for continuity — same objects, colours and setting across scenes):
{story}

DRAW AND ANIMATE THESE SCENES:
{rows}

OUTPUT JSON ONLY: {{"scenes": [{{"scene": n, "svg": "<rect .../> <g id=\\"s1_tray\\">…</g> …",
"js": "K.drop('#s1_tray', 0.4); K.label(1.2, 'Cloudy', 540, 600); …"}}]}}"""
        set_step("director")
        res = ask_json(SYSTEM, prompt, max_tokens=32000)
        for s in res.get("scenes") or []:
            try:
                i = int(s["scene"]) - 1
            except (KeyError, TypeError, ValueError):
                continue
            if i in b and isinstance(s.get("svg"), str) and isinstance(s.get("js"), str):
                out[i] = {"svg": s["svg"], "js": s["js"]}
    return out


UNSAFE = re.compile(r"\b(fetch|XMLHttpRequest|WebSocket|import\s*\(|localStorage|document\.cookie|navigator\.|"
                    r"window\.open|eval|Function\s*\()", re.I)


def _html(sc: dict, dur: float, cid: str) -> str:
    svg = re.sub(r"<\s*/?\s*script[^>]*>", "", sc.get("svg", ""), flags=re.I)
    svg = re.sub(r"\son\w+\s*=\s*\"[^\"]*\"", "", svg)              # no inline event handlers
    js = sc.get("js", "")
    if UNSAFE.search(js):
        js = "/* removed: not allowed */"
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<script src="assets/lib/gsap.min.js"></script><script src="assets/lib/kit2d.js"></script>
<style>html,body{{margin:0;background:#f4efe6}}#root{{position:relative;width:{W}px;height:{H}px;overflow:hidden}}
#stage{{position:absolute;left:0;top:0}} text{{font-family:Inter,'Helvetica Neue',Arial,sans-serif}}</style>
</head><body>
<div id="root" data-composition-id="{cid}" data-start="0" data-duration="{dur:.3f}" data-width="{W}" data-height="{H}">
<svg id="stage" viewBox="0 0 1080 1920" width="{W}" height="{H}" xmlns="http://www.w3.org/2000/svg">
<g id="cam">{svg}<g id="fx"></g></g>
</svg></div>
<script>
const tl = gsap.timeline({{ paused: true }});
K.tl = tl;
try {{
{js}
}} catch (e) {{ console.error("scene script error: " + e.message); }}
tl.to({{}}, {{ duration: {dur:.3f} }}, 0);
window.__timelines = window.__timelines || {{}}; window.__timelines["{cid}"] = tl;
</script></body></html>"""


def render_one(sc: dict, dur: float, out_mp4: Path, workdir: Path, i: int) -> bool:
    from .hf_render import HF_BIN, NODE, _run
    proj = Path(workdir) / f"scene2d_{i:02d}"
    shutil.rmtree(proj, ignore_errors=True)
    lib = proj / "assets" / "lib"
    lib.mkdir(parents=True)
    shutil.copy(NODE / "gsap" / "dist" / "gsap.min.js", lib)
    shutil.copy(ROOT / "hyperframes" / "lib" / "kit2d.js", lib)
    (proj / "index.html").write_text(_html(sc, dur, f"s{i}"), encoding="utf-8")
    try:
        _run([HF_BIN, "render", "--output", out_mp4, "--quality", "looks", "--fps", V["fps"]], cwd=proj, timeout=900)
        return Path(out_mp4).exists() and Path(out_mp4).stat().st_size > 10000
    except Exception as e:
        log(f"Scene {i + 1}: 2D render failed ({str(e)[-300:]})")
        return False


def _render_all(specs, idx, lengths, files, workdir) -> dict[int, bool]:
    with ThreadPoolExecutor(int(D2.get("workers", 2))) as ex:
        res = list(ex.map(lambda i: render_one(specs[i], lengths[i], files[i], workdir, i) if specs[i] else False, idx))
    return dict(zip(idx, res))


FIX_SYSTEM = SYSTEM + "\nYou are fixing scenes a reviewer rejected. Fix exactly what is wrong; keep what works."


def fix(script, scenes, lengths, specs, bad: dict[int, str], frames: dict[int, str]) -> dict[int, dict]:
    from .llm import ask_json, set_step
    rows = "\n\n".join(f"SCENE {i + 1} ({lengths[i]:.1f} s): \"{scenes[i].get('text', '')}\"\n beats: {_beats_text(scenes[i])}\n"
                       f" PROBLEM: {p}\n CURRENT SVG: {specs[i].get('svg', '')[:9000]}\n CURRENT JS: {specs[i].get('js', '')[:4000]}"
                       for i, p in bad.items())
    set_step("director-fix")
    res = ask_json(FIX_SYSTEM, f"""{KIT}

TOPIC: {script.get('topic') or script.get('title', '')}
The attached image shows the middle frame of each rejected scene (in order).

{rows}

OUTPUT JSON ONLY: {{"scenes": [{{"scene": n, "svg": "...", "js": "..."}}]}}""", max_tokens=24000,
                   images=[frames[i] for i in bad if frames.get(i)][:6])
    out = {}
    for s in res.get("scenes") or []:
        try:
            i = int(s["scene"]) - 1
        except (KeyError, TypeError, ValueError):
            continue
        if i in bad and isinstance(s.get("svg"), str) and isinstance(s.get("js"), str):
            out[i] = {"svg": s["svg"], "js": s["js"]}
    return out


def draw_pass(script: dict, scenes: list[dict], lengths: list[float], files: list[Path], workdir) -> list[bool]:
    import time
    t0 = time.time()
    workdir = Path(workdir)
    n = len(scenes)
    specs = plan(script, scenes, lengths)
    log(f"2D director drew {sum(1 for s in specs if s)}/{n} scenes")
    missing = [i for i in range(n) if not specs[i]]
    if missing:                                   # a batch came back incomplete: ask once more for those
        more = plan(script, [scenes[i] for i in missing], [lengths[i] for i in missing])
        for k, i in enumerate(missing):
            specs[i] = more[k] or {}
    done_map = _render_all(specs, list(range(n)), lengths, files, workdir)
    done = [bool(done_map.get(i)) for i in range(n)]
    log(f"2D scenes rendered {sum(done)}/{n} in {(time.time() - t0) / 60:.1f} min")
    (workdir / "scenes2d.json").write_text(json.dumps(specs, indent=1), encoding="utf-8")
    if D2.get("scene_check", True) and any(done):
        try:
            _check_and_redraw(script, scenes, lengths, files, workdir, specs, done)
        except Exception as e:
            log(f"2D scene check skipped ({str(e)[:200]})")
        (workdir / "scenes2d.json").write_text(json.dumps(specs, indent=1), encoding="utf-8")
    return done


def _check_and_redraw(script, scenes, lengths, files, workdir, specs, done) -> None:
    from .llm import ask_json, set_step
    from .scene3d import _scene_sheet
    idx = [i for i, ok in enumerate(done) if ok]
    sheet = workdir / "scene_check.jpg"
    mids = _scene_sheet(files, lengths, idx, sheet)
    lines = "\n".join(f"SCENE {i + 1}: voice says \"{scenes[i].get('text', '')}\"" for i in idx)
    set_step("director-verify")
    out = ask_json("You check the scenes of a 2D animated explainer reel before they are joined. You are strict and "
                   "judge like a normal viewer on a phone.", f"""{lines}

scene_check.jpg shows 3 frames (start, middle, end) of each scene, labelled SCENE n.
A scene is BAD if: a viewer can't tell what it shows or it doesn't show what the voice says; the frames don't
change (nothing happens); a frame is empty or broken (missing drawing, shapes in the wrong place, overlapping
mess); the thing the voice names is small or unrecognisable; text is cut off. Simple flat drawings are the
STYLE — that is fine; judge clarity and correctness.
OUTPUT JSON ONLY: {{"bad": [{{"scene": 3, "problem": "what is wrong, and what the frame should show instead"}}]}}""",
                   max_tokens=2000, images=[str(sheet)])
    bad = {int(b["scene"]) - 1: str(b.get("problem", ""))[:400] for b in (out.get("bad") or [])
           if isinstance(b, dict) and str(b.get("scene", "")).isdigit() and int(b["scene"]) - 1 in idx}
    failed = [i for i, ok in enumerate(done) if not ok and specs[i]]
    for i in failed:
        bad.setdefault(i, "the scene failed to render (likely a script error) — redraw it more simply")
    if not bad:
        log(f"2D scene check: all {len(idx)} scene(s) look right")
        return
    log("2D scene check: redrawing " + "; ".join(f"scene {i + 1}: {p[:120]}" for i, p in bad.items()))
    new = fix(script, scenes, lengths, specs, bad, mids)
    tmp_files = {i: Path(files[i]).with_name(f"redo_{Path(files[i]).name}") for i in new}
    with ThreadPoolExecutor(int(D2.get("workers", 2))) as ex:
        res = list(ex.map(lambda i: render_one(new[i], lengths[i], tmp_files[i], workdir, i), list(new)))
    for i, ok in zip(list(new), res):
        if ok:
            tmp_files[i].replace(files[i])
            specs[i] = new[i]
            done[i] = True
            log(f"Scene {i + 1}: redrawn")
        else:
            tmp_files[i].unlink(missing_ok=True)
            log(f"Scene {i + 1}: redraw failed (kept the first version)")

"""2D animated explainer scenes: Claude draws each scene as an SVG illustration and animates it with GSAP
(hyperframes/lib/kit2d.js), HyperFrames renders it to a clip. Invisible things (air, cold, heat, flow) are easy
to show in 2D, every action lands on its spoken word, and a scene renders in seconds instead of an hour.

Same contract as the Blender pass: fills `files[i]` with a clip of `lengths[i]` seconds and returns done[i].
After rendering, Claude checks 3 frames of every scene against its line and the wrong ones are redrawn once.
"""
import json
import os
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

SYSTEM = """You are the art director and lead animator of a hugely popular explainer channel with a rich,
polished 2.5D style: it LOOKS like a soft 3D render (solid objects with volume, perspective, lit faces,
shine and soft shadows, things that turn in space) but is drawn in SVG — believable real things, depth,
and lively, springy, constant motion.
You draw in SVG and animate with GSAP. Viewers understand every scene in one second with the sound off,
and nothing on screen is ever completely still."""

KIT = """CANVAS: one SVG, viewBox 0 0 1080 1920 (portrait phone). Your markup goes inside <g id="cam">, so
K.zoom() can push in. Effects created by K.* appear on top automatically.
SAFE ZONE: the title covers y 280-480 and the captions cover y 1280-1460. The SUBJECT, its action, labels,
ticks and everything that moves stay inside y 500-1240 and x 90-990 AT ALL TIMES (also after a move or zoom);
centre the subject around y 870. Labels go at y 540-1200 where they don't cover the subject. Background and
ground can fill the whole canvas.
STYLE (same for every scene, so the reel looks like one film):
- A SET WITH DEPTH, full-bleed: back layer (wall/sky, url(#g_wall) / url(#g_sky), with 1-2 soft background
  details: a window, shelf, tiles, distant hills — slightly blurred with filter="url(#blur_bg)"), middle layer
  (the counter/table/road/floor where the action is: url(#g_counter), url(#g_wood), url(#g_floor), url(#g_road)
  with a lighter front edge), and sometimes a foreground element at the edge. Group layers (<g id="s1_back">,
  <g id="s1_mid">, <g id="s1_front">) so you can move them for parallax. Never pure white or black.
- REAL-LOOKING SHADING (this is what makes it look real): main shapes are filled with the ready GRADIENTS,
  never flat colours: url(#g_ice) url(#g_cloudy) url(#g_water) url(#g_metal) url(#g_wood) url(#g_red)
  url(#g_blue) url(#g_green) url(#g_yellow) url(#g_white) url(#g_skin). Add: filter="url(#shadow)" on each main
  object (url(#shadow_sm) on small ones); a soft CONTACT SHADOW under things that stand on a surface
  (<ellipse fill="url(#g_contact)" .../>); white HIGHLIGHTS on glossy things (a rounded white shape at
  40-70% opacity on the lit top-left side); a slightly darker shade on the right/bottom side. Light comes
  from the top-left. Light, film grain and a vignette are added over every scene automatically.
- 2.5D LOOK: objects have VOLUME — seen from slightly above in a three-quarter view (top + front + side
  visible), lit from the top-left: light top, mid front, darker side, shine, rim light, contact shadow.
  Build solid forms with the 3D shapes below (K.box3d, K.cyl3d, K.sphere3d, K.slab), then add details on top
  (handles, labels, lids, wheels, windows) as SVG or more 3D shapes. Surfaces (counter, table, road, floor) are
  in perspective with K.slab. No thick cartoon outlines: no outline, or a thin one (2-3 px) on details.
  Things can TURN in space (K.spinY) — a cube tumbling as it falls, a product slowly rotating — avoid
  ending a turn at exactly 0/90/180 degrees (looks flat); 20-40 degrees off looks most 3D.
- Cutaways and diagrams (inside a cube, inside a cooler) may be flatter, but keep the gradients and shine.
- Colours: ink #23303b, cold #7cc8ff, hot #ff8a3d, red #e63946, green #2a9d8f, yellow #ffd84a,
  skin tones #f1c9a5, #c68a62, #8d5a3b (or url(#g_skin)).
- DRAW REAL THINGS RECOGNISABLY AND IN DETAIL: the right silhouette, real proportions and 5-10 telling
  details (a cooler: rounded box, white lid with a hinge line, side handles, a drain plug, a logo panel; an ice
  tray: grid of cube wells with rims and a lip; a car: body panels, windows with reflections, wheels with tyres,
  rims and hubs, lights, door lines). Big: the thing the voice talks about is 45-75% of the canvas width.
  People: friendly cartoon people with real proportions, a face (eyes, brows, mouth), hair, clothes with
  folds and shading, hands — never stick figures.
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
  LIFE: K.float(sel, t0, t1, amp)  K.breathe(sel, t0, t1)  K.sway(sel, t0, t1, deg)  K.wobble(sel, t)  K.blink(eyesSel, t0, t1)
        K.glint(sel, t)  (a shine sweeps across glass/ice/metal)
  CAMERA: K.zoom(t, k, cx, cy, dur)  K.pan(t0, t1, dx, dy)  K.parallax([["#s1_back", 0.3], ["#s1_front", 1.5]], t0, t1, dx)
        (a slow drift is already applied to every scene; zoom/pan/parallax add to it)
  3D SHAPES (lit, shaded, with contact shadows; pass parent: "#s1_obj" to put them in a group of yours):
        K.box3d({id, parent, x, y, w, h, d, material, color, yaw, round})  x,y = centre of the BOTTOM on
            screen; w wide, h tall, d deep; yaw = turn in degrees; round = rounded edges (8-30)
        K.cyl3d({id, parent, x, y, r, h, material, color, open, inner, fill})  cup, can, jar, glass, plate, bottle;
            material "glass" is see-through, fill 0-1 shows a drink inside (inner = its colour)
        K.sphere3d({id, parent, cx, cy, r, color, material, floorY})  ball, fruit, planet, head; material "bubble" for air
        MATERIAL — ALWAYS SAY WHAT A THING IS MADE OF, so it looks like it: "ice" (clear ice: see-through, frosty
        edges, cracks, tiny bubbles, cold shine), "ice_cloudy" (milky ice with a white core), "glass", "water",
        "metal", "wood", "cardboard", "plastic", "rubber", "matte". Ice must never be a plain white/blue block.
        K.slab({id, parent, x, y, w, d, color})  a surface in perspective, front edge at y (counter, table, road)
        K.spinY(sel, t0, t1, deg)  turns a box3d in 3D;  K.contact(x, y, w)  a soft contact shadow
        Draw order = depth: back layer first, then the slab, then objects (back ones first), then effects.
  LAYOUT — DO THIS FIRST IN EVERY SCENE (the kit then places things correctly for you):
        K.view(ppm)  the scene's scale in pixels per metre: pick it from the MAIN thing so it fills about a third
            of the frame or more: a 0.1 m kernel → K.view(3500); a 0.3 m pot → K.view(1400); a 0.9 m oven →
            K.view(600); a 1.7 m person → K.view(380); a room → K.view(250). Things too big for that scale are
            shrunk or (people) shown waist/chest-up automatically.
        K.floor({y, color})  the floor (default y 1240);  K.table({name: "table", y: 1060, x0: 150, x1: 930,
            material: "wood"})  a table or counter top (name it "counter" for a kitchen counter) — these draw
            the surface AND register it.  K.surface(name, y, x0, x1)  registers a surface you drew yourself.
        K.sprite("key", {on: "table", x})  and  K.person("key", {on: "floor", x, pose})  — give NO h and NO y:
            the real picture gets its REAL size at this scene's scale and stands exactly on that surface.
        K.px(metres)  sizes for what you draw: K.box3d({on: "table", x, w: K.px(0.3), h: K.px(0.07), d:
            K.px(0.2), material: "glass"}) — box3d/cyl3d with `on` stand on that surface too (and anything given
            a y just above/below a surface snaps onto it). air: true = it really flies, falls or floats (keeps
            your y); stack: true = it rests on another object (keeps your y).
        Labels, objects and K.zoom are kept inside the safe area automatically — still aim for it yourself.
  REAL PICTURES (when a "REAL PICTURES READY" list is given below — these look far more real than drawing):
        K.sprite("key", {id, parent, on, x, yaw})  a REAL photo-like picture of the object (rendered from a
            real 3D model), real size, standing on the surface `on`; yaw = which angle (the listed angles;
            -20 = a nice three-quarter view); a contact shadow is added. (h / y only to break the rules on
            purpose, e.g. a giant close-up insert.)
        K.turnSprite(sel, t0, t1, toYaw)  the real object turns to another angle (looks like a 3D spin)
        K.person("key", {id, parent, on: "floor", x, pose, crop})  a REAL-LOOKING person, real size at this
            scene's scale, feet on the floor; at a close scale (a small object) the kit shows them waist- or
            chest-up by itself so the hands and the object read clearly; crop "waist"/"chest" forces it.
            K.pose(sel, t, "point") changes pose. People stand on the FLOOR, never on a table or counter.
        K.photoBg("key", {id, parent, auto, push})  a REAL photo of the place as the WHOLE background, with
            depth: it gently pushes in by itself (auto: false to stop that). Put it FIRST: a <g id="s1_set"></g>
            placeholder in the svg, then K.photoBg("p1", {id: "s1_bg", parent: "#s1_set"}) in the js.
            K.photoPan(t0, t1, amount, "#s1_bg")  the camera slides sideways through the photo (-1..1) — near
            things move more than far ones, like real 3D;  K.photoPush(t0, t1, amount, "#s1_bg")  pushes in (0..1).
            Place objects on the photo's real surfaces (look at where the counter/floor/road is in the photo
            description) and keep their sizes believable. With a photo background, don't draw a set yourself.
        ONE LOOK: real pictures, drawn objects and the set must look like ONE scene: draw the set and every
        drawn object in the shaded 2.5D style (box3d/cyl3d/slab with materials, g_* gradients, contact shadows),
        never flat cartoon shapes next to a real picture; same light (from the top-left); real sizes in
        proportion; everything standing on the same floor or surface. Every object stays fully inside the
        frame (x 60-1020) at every moment, also after K.zoom.
        Animate real pictures like anything else (K.drop, K.move, K.float, K.squash, K.zoom on them). Drawn
        effects (bubbles, cold waves, arrows, labels, frost, steam) go ON TOP of them. Use a real picture for
        every listed object in every scene it appears in; draw (box3d/cyl3d/paths) only what has none.
  LIQUID & AIR: K.pour(t0, t1, {x1, y1, x2, y2, color})  K.splash(t, {x, y, color})  K.ripple(t, {x, y})
        K.steam(t0, t1, {x, y})  K.frost(t0, t1, {x, y, w, h})  K.particles(t0, t1, {x, y, w, h, color, dir})
  Plain GSAP works too: tl.to("#s2_lid", {rotation: -70, transformOrigin: "0% 100%", duration: 0.5}, 1.2).
  Transforms on SVG elements: for a pivot in CANVAS coordinates use svgOrigin: "x y" (e.g. a lid hinged at its
  back-left corner: svgOrigin: "280 770"); transformOrigin: "50% 50%" is relative to the element itself.
  Don't put a label where it hides the subject.
RULES FOR MOTION (this channel is known for LOTS of lively animation):
- MOTION DENSITY: a new animation starts at least every 0.6 s. Use 8-15 animation calls per scene.
- Everything alive has idle motion all scene long: objects float or breathe gently, people blink and sway,
  liquids ripple, cold/heat waves keep drifting, particles float. Glossy things get a K.glint on a beat.
- Springy, physical motion: anticipation and overshoot (ease "back.out(1.7)", "elastic.out(1,0.4)"), a K.wobble
  or K.squash when something lands, follow-through (a splash after a pour, a ripple after a drop).
- Camera life: each scene has one camera idea (a push-in to the key detail with K.zoom on the key word, a pan
  that follows the action, or parallax between layers).
- SOMETHING MOVES IN EVERY SECOND. The action the line describes happens ON its word (use the beats:
  word@seconds) — the lid opens at "open@1.4", water pours at "pour@0.8". Nothing important before its word.
- Show the PROCESS, not just objects: before → action → after. A short scene (2-3 s) = one clear action.
- Every scene starts already drawn (no empty first frame) and the subject is visible all the time.
- A gentle K.zoom or slow move in long scenes keeps it alive.
- Vary the composition between scenes (close-up, cutaway, side view, top view), same style and colours."""


def _beats_text(sc: dict) -> str:
    return str(sc.get("_beats") or "")


PICS_TEXT = ""      # set by draw_pass: the director's list of ready real pictures
PICS_SHEET = ""     # set by draw_pass: one image showing every real picture with its name


def plan(script: dict, scenes: list[dict], lengths: list[float]) -> list[dict]:
    """→ [{"svg": "...", "js": "..."}] per scene, in two batches so each answer stays a good size."""
    from .llm import ask_json, set_step
    out: list[dict] = [{} for _ in scenes]
    idx = list(range(len(scenes)))
    per = max(1, int(D2.get("batch", 2)))
    batches = [idx[k:k + per] for k in range(0, len(idx), per)]
    story = "\n".join(f"{i + 1}. {s.get('text', '')}" for i, s in enumerate(scenes))
    for b in [b for b in batches if b]:
        rows = "\n".join(f"SCENE {i + 1} ({lengths[i]:.1f} s): \"{scenes[i].get('text', '')}\"\n  beats: {_beats_text(scenes[i])}"
                         for i in b)
        prompt = f"""{KIT}

{PICS_TEXT}

TOPIC: {script.get('topic') or script.get('title', '')}
THE WHOLE STORY (for continuity — same objects, colours and setting across scenes):
{story}

DRAW AND ANIMATE THESE SCENES:
{rows}

OUTPUT JSON ONLY: {{"scenes": [{{"scene": n, "svg": "<rect .../> <g id=\\"s1_tray\\">…</g> …",
"js": "K.drop('#s1_tray', 0.4); K.label(1.2, 'Cloudy', 540, 600); …"}}]}}"""
        set_step("director")
        res = ask_json(SYSTEM, prompt, max_tokens=32000, images=[PICS_SHEET] if PICS_SHEET else None)
        for s in res.get("scenes") or []:
            try:
                i = int(s["scene"]) - 1
            except (KeyError, TypeError, ValueError):
                continue
            if i in b and isinstance(s.get("svg"), str) and isinstance(s.get("js"), str):
                out[i] = {"svg": s["svg"], "js": s["js"]}
    return out


# shared look: gradients, shadows, light, grain — every scene gets these (ids usable in the director's SVG)
DEFS = """<defs>
<filter id="shadow" x="-30%" y="-30%" width="160%" height="170%"><feDropShadow dx="0" dy="16" stdDeviation="14"
  flood-color="#1b2630" flood-opacity="0.30"/></filter>
<filter id="shadow_sm" x="-30%" y="-30%" width="160%" height="170%"><feDropShadow dx="0" dy="6" stdDeviation="6"
  flood-color="#1b2630" flood-opacity="0.28"/></filter>
<filter id="soft"><feGaussianBlur stdDeviation="6"/></filter>
<filter id="blur_bg"><feGaussianBlur stdDeviation="4"/></filter>
<filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="12" result="b"/>
  <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="frost" x="0" y="0" width="100%" height="100%"><feTurbulence type="fractalNoise" baseFrequency="0.045 0.09"
  numOctaves="3" seed="3"/><feColorMatrix type="matrix" values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 0 1.6 -0.55"/></filter>
<filter id="grain"><feTurbulence type="fractalNoise" baseFrequency="0.85" numOctaves="2" seed="7"/>
  <feColorMatrix type="saturate" values="0"/></filter>
<linearGradient id="g_ice" x1="0" y1="0" x2="0.3" y2="1"><stop offset="0" stop-color="#f7fdff"/><stop offset="0.55"
  stop-color="#d6f1ff"/><stop offset="1" stop-color="#a9dcf5"/></linearGradient>
<linearGradient id="g_cloudy" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1"
  stop-color="#dfe9ee"/></linearGradient>
<linearGradient id="g_water" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8ccdf7"/><stop offset="1"
  stop-color="#2f7fc4"/></linearGradient>
<linearGradient id="g_metal" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#8d9ba6"/><stop offset="0.35"
  stop-color="#eef2f5"/><stop offset="0.6" stop-color="#b9c4cc"/><stop offset="1" stop-color="#7b8a95"/></linearGradient>
<linearGradient id="g_wood" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#dba673"/><stop offset="1"
  stop-color="#a7693c"/></linearGradient>
<linearGradient id="g_red" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ff6f6f"/><stop offset="1"
  stop-color="#c22f3b"/></linearGradient>
<linearGradient id="g_blue" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6fb6f0"/><stop offset="1"
  stop-color="#2d6fb3"/></linearGradient>
<linearGradient id="g_green" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4fc3a8"/><stop offset="1"
  stop-color="#1f7f72"/></linearGradient>
<linearGradient id="g_yellow" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe680"/><stop offset="1"
  stop-color="#f2b705"/></linearGradient>
<linearGradient id="g_white" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1"
  stop-color="#dfe5ea"/></linearGradient>
<linearGradient id="g_skin" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f6d3b3"/><stop offset="1"
  stop-color="#dfa985"/></linearGradient>
<linearGradient id="g_wall" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d9e8ec"/><stop offset="1"
  stop-color="#b7ccd3"/></linearGradient>
<linearGradient id="g_counter" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6d6762"/><stop offset="1"
  stop-color="#4a4541"/></linearGradient>
<linearGradient id="g_floor" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#a97f5f"/><stop offset="1"
  stop-color="#6e4e37"/></linearGradient>
<linearGradient id="g_sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8fc9ee"/><stop offset="1"
  stop-color="#dff1fb"/></linearGradient>
<linearGradient id="g_road" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#55595e"/><stop offset="1"
  stop-color="#2f3237"/></linearGradient>
<radialGradient id="g_contact" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#1b2630" stop-opacity="0.45"/>
  <stop offset="1" stop-color="#1b2630" stop-opacity="0"/></radialGradient>
<radialGradient id="g_light" cx="0.5" cy="0.38" r="0.7"><stop offset="0" stop-color="#fff6e0" stop-opacity="0.22"/>
  <stop offset="1" stop-color="#fff6e0" stop-opacity="0"/></radialGradient>
<radialGradient id="g_vignette" cx="0.5" cy="0.47" r="0.75"><stop offset="0.6" stop-color="#000" stop-opacity="0"/>
  <stop offset="1" stop-color="#0b1218" stop-opacity="0.35"/></radialGradient>
</defs>"""


UNSAFE = re.compile(r"\b(fetch|XMLHttpRequest|WebSocket|import\s*\(|localStorage|document\.cookie|navigator\.|"
                    r"window\.open|eval|Function\s*\()", re.I)


PICS_JSON = "{}"     # set by draw_pass: what real pictures the scene pages can use


def _html(sc: dict, dur: float, cid: str) -> str:
    svg = re.sub(r"<\s*/?\s*script[^>]*>", "", sc.get("svg", ""), flags=re.I)
    svg = re.sub(r"\son\w+\s*=\s*\"[^\"]*\"", "", svg)              # no inline event handlers
    js = sc.get("js", "")
    if UNSAFE.search(js):
        js = "/* removed: not allowed */"
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<script src="assets/lib/gsap.min.js"></script><script>window.PICS = {PICS_JSON}; window.__dur = {dur:.3f};</script><script src="assets/lib/kit2d.js"></script>
<style>html,body{{margin:0;background:#f4efe6}}#root{{position:relative;width:{W}px;height:{H}px;overflow:hidden}}
#stage{{position:absolute;left:0;top:0}} text{{font-family:Inter,'Helvetica Neue',Arial,sans-serif}}</style>
</head><body>
<div id="root" data-composition-id="{cid}" data-start="0" data-duration="{dur:.3f}" data-width="{W}" data-height="{H}">
<svg id="stage" viewBox="0 0 1080 1920" width="{W}" height="{H}" xmlns="http://www.w3.org/2000/svg">
{DEFS}
<g id="drift"><g id="cam">{svg}<g id="fx"></g></g></g><g id="hud"></g>
<rect width="1080" height="1920" fill="url(#g_light)" pointer-events="none"/>
<rect width="1080" height="1920" fill="url(#g_vignette)" pointer-events="none"/>
<rect width="1080" height="1920" filter="url(#grain)" opacity="0.07" pointer-events="none"/>
</svg></div>
<script>
const tl = gsap.timeline({{ paused: true }});
K.tl = tl;
try {{
{js}
}} catch (e) {{ console.error("scene script error: " + e.message); }}
tl.fromTo("#drift", {{ scale: 1.0, svgOrigin: "540 880" }}, {{ scale: 1.045, svgOrigin: "540 880", duration: {dur:.3f},
  ease: "sine.inOut", immediateRender: true }}, 0);   // the camera is never completely still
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
    pics = Path(workdir) / "pics"
    if pics.exists() and PICS_JSON != "{}":
        shutil.copytree(pics, proj / "assets" / "pics", dirs_exist_ok=True)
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

{PICS_TEXT}

TOPIC: {script.get('topic') or script.get('title', '')}
The attached image shows the middle frame of each rejected scene (in order).

{rows}

OUTPUT JSON ONLY: {{"scenes": [{{"scene": n, "svg": "...", "js": "..."}}]}}""", max_tokens=24000,
                   images=([frames[i] for i in bad if frames.get(i)][:5] + ([PICS_SHEET] if PICS_SHEET else [])))
    out = {}
    for s in res.get("scenes") or []:
        try:
            i = int(s["scene"]) - 1
        except (KeyError, TypeError, ValueError):
            continue
        if i in bad and isinstance(s.get("svg"), str) and isinstance(s.get("js"), str):
            out[i] = {"svg": s["svg"], "js": s["js"]}
    return out


def _places(script: dict, scenes: list[dict]) -> list[str]:
    """Up to 3 real places the story happens in, as photo searches (e.g. "kitchen counter close up")."""
    from .llm import ask_json, set_step
    story = "\n".join(f"{i + 1}. {s.get('text', '')}" for i, s in enumerate(scenes))
    set_step("places")
    out = ask_json("You choose background photos for an explainer reel.", f"""TOPIC: {script.get('topic') or script.get('title', '')}
STORY:
{story}

Which REAL places does this story happen in? Give 1-3 short stock-photo searches for EMPTY backgrounds of those
places (no people, room in the middle for objects), e.g. "kitchen counter close up", "night city street",
"freezer inside". Skip scenes that are diagrams, space or inside an object. Most reels need 1-2.
OUTPUT JSON ONLY: {{"places": ["kitchen counter close up"]}}""", max_tokens=400)
    return [str(p)[:60] for p in (out.get("places") or []) if str(p).strip()][:3]


def _real_pictures(script: dict, scenes: list[dict], workdir: Path) -> None:
    """Finds real models/photos for the story's objects and real place photos, renders them as pictures."""
    global PICS_JSON, PICS_TEXT, PICS_SHEET
    PICS_JSON, PICS_TEXT, PICS_SHEET = "{}", "", ""
    if not (D2.get("pictures", {}) or {}).get("enabled", True):
        return
    from . import sprites
    refs, ready = [], {}
    try:
        from . import references
        refs = references.fetch(references.cast(script, scenes), workdir)
    except Exception as e:
        log(f"Story objects unavailable ({str(e)[:200]})")
    if refs and CFG.get("models3d", {}).get("enabled", True):
        try:
            from . import models3d
            ready = models3d.find(refs, workdir)
            models3d.cleanup_cache()
        except Exception as e:
            log(f"Ready-made models unavailable ({str(e)[:200]})")
    places = []
    if os.environ.get("PEXELS_API_KEY"):
        try:
            places = _places(script, scenes)
        except Exception as e:
            log(f"Places skipped ({str(e)[:150]})")
    try:
        pics = sprites.gather(refs, ready, places, workdir)
    except Exception as e:
        log(f"Real pictures unavailable ({str(e)[:200]}); the director draws everything")
        return
    if pics["objects"] or pics["backgrounds"]:
        PICS_JSON = json.dumps(sprites.manifest(pics))
        PICS_TEXT = sprites.for_director(pics)
        try:
            PICS_SHEET = sprites.sheet(pics, Path(workdir) / "pictures_sheet.jpg")
            PICS_TEXT += ("\n(pictures_sheet.jpg shows each real picture with its name: LOOK at it — see each "
                          "object's real shape, where its base, top and handles are, and how tall vs wide it is — "
                          "and place, size and stack them so they look right together)")
        except Exception as e:
            log(f"Picture sheet skipped ({str(e)[:120]})")
    drawn = [it for it in refs if it["key"] not in pics["objects"] and not it.get("pure_effect")
             and it.get("use") in (None, "reference")]
    if drawn:
        PICS_TEXT += ("\n\nNO REAL PICTURE — YOU DRAW THESE, CAREFULLY (they must be instantly recognisable, at a "
                      "real size next to the other things, standing on a surface, in the shaded 2.5D style with the "
                      "right MATERIAL: glass → see-through with edge highlights, metal → bands, wood → grain…):\n"
                      + "\n".join(f'- "{it["key"]}"{" (MAIN)" if it.get("main") else ""}: {it.get("looks_like") or it.get("search", "")}'
                                   for it in drawn[:8]))


def draw_pass(script: dict, scenes: list[dict], lengths: list[float], files: list[Path], workdir) -> list[bool]:
    import time
    t0 = time.time()
    workdir = Path(workdir)
    n = len(scenes)
    _real_pictures(script, scenes, workdir)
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


def _check_and_redraw(script, scenes, lengths, files, workdir, specs, done, only=None, rounds=None) -> None:
    from .llm import ask_json, set_step
    from .scene3d import _scene_sheet
    rounds = int(D2.get("check_rounds", 2)) if rounds is None else rounds
    idx = [i for i, ok in enumerate(done) if ok and (only is None or i in only)]
    if not idx and only is not None:
        return
    sheet = workdir / "scene_check.jpg"
    mids = _scene_sheet(files, lengths, idx, sheet)
    lines = "\n".join(f"SCENE {i + 1}: voice says \"{scenes[i].get('text', '')}\"" for i in idx)
    set_step("director-verify")
    out = ask_json("You check the scenes of a 2D animated explainer reel before they are joined. You are strict and "
                   "judge like a normal viewer on a phone.", f"""{lines}

scene_check.jpg shows 3 frames (start, middle, end) of each scene, labelled SCENE n.
A scene is BAD if: a viewer can't tell what it shows or it doesn't show what the voice says; the frames don't
change (nothing happens); a frame is empty or broken (missing drawing, shapes in the wrong place, overlapping
mess); the thing the voice names is small or unrecognisable; text or the main object is cut off at the frame
edge; sizes are wrong (a person standing on a table, a person as big as a car, a tiny object next to a whole
tiny person); real-looking pictures clash with flat cartoon drawings next to them. The STYLE is shaded 2.5D
drawings mixed with real-looking pictures of objects and people — that is fine; judge clarity, sizes and
correctness.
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
    redrawn = [i for i, ok in zip(list(new), res) if ok]
    if redrawn and rounds > 1:
        log(f"2D scene check: looking again at the {len(redrawn)} redrawn scene(s)")
        _check_and_redraw(script, scenes, lengths, files, workdir, specs, done, only=set(redrawn), rounds=rounds - 1)

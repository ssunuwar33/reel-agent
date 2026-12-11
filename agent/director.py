"""The director: Claude Code writes a short Blender script for every scene of an approved script."""
import json

from .config import log
from .llm import ask_json
try:
    from .llm import set_step
except ImportError:          # older llm.py without token tracking
    def set_step(_name):
        pass

HEADER = "from kit import *\nimport kit, math, random\nfrom mathutils import Vector\n"

KIT_MANUAL = '''BLENDER TOOLKIT (from kit import * is already done; metres; Z is UP; times in SECONDS; angles in DEGREES)
Lighting & world
  sky(kind, strength=1, sun_angle=None, turn=0)   kind: day|sunset|sunrise|overcast|night|studio|space|indoor
        (uses the real sky photo from your "assets.hdri" automatically, plus a sun for crisp shadows)
  ground(kind, size=400, color=None, texture=None, z=0)  kind: sand|grass|concrete|asphalt|snow|water|rock|floor|studio|none
  area(loc, power=500, color, size=3)   point_light(loc, power=200, color)   stars(n)
Materials
  mat(kind_or_hex, color=None, rough=None, metal=None, glass=None, emit=None, emit_strength=None, alpha=None, texture=None)
        presets: concrete asphalt steel aluminium chrome gold copper iron glass water ice plastic rubber wood
                 grass sand snow rock brick fabric paper skin white black screen  (texture = a key from assets.textures)
  glow(obj, color, strength=6, pulse=0)       make something shine / pulse (pulses per second)
Shapes (all return the object; loc = centre; rot = degrees; m = material)
  box(size=(x,y,z), loc, rot, m, bevel=0.02)
  cyl(r, h, loc, rot, m, r_top=None, hollow=0, arc=360, hole=None)   r_top → cone/frustum; hollow = wall
        thickness (tube/ring); hole=(r_bottom, r_top) → bowls, sloped stadium stands, cups, funnels;
        arc<360 → CUTAWAY (slice removed, facing the camera side -Y)
  cone(r, h, loc, rot, m)   sphere(r, loc, m, scale=(1,1,1), half=False)   torus(R, r, loc, rot, m, scale)
  plane(size=(x,y), loc, rot, m)   tube(points, radius, m)  (pipes, cables, rails)   arrow(start, end, color)
  text(body, size, loc, m)   (3D label that turns to face the camera; keep to 1-3 words)
  model(key, loc, rot, size)  a real Poly Haven model you requested in assets.models (may return None → build it yourself)
Arranging
  group(name, *objs) → one handle to move/rotate/scale together    copy(obj, loc, rot, scale)
  ring_of(obj, count, radius, z=None, squash=1, face_center=True, start=0, arc=360)  (seats, bolts, blades)
  row_of(obj, count, step=(dx,dy,dz))       obj.scale = (sx, sy, sz) to squash circles into ovals
Storytelling (use these to ACT OUT what the line says)
  person(loc, pose, color, skin, rot=0, scale=1)   pose: stand|point|wave|cheer|think|type (seated, typing)|walk|sit
        a simple 1.75 m person facing -Y; returns a handle you can move()/follow()/rotate
  screen(text_, loc, size=(1.6,0.9), rot=0, color, text_color)   glowing monitor/phone/display with short text
  signal(start, end, t0, dur, color, size=0.2, arc=0)   a glowing pulse travelling A→B (radio, message, data, a throw)
  counter(start, end, t0, t1, loc, size, decimals=0, prefix="", suffix="")   a number counting up/down on screen
  show(obj, t) / hide(obj, t)   make something appear / disappear at time t (before → after)
  follow(obj, points, t0, t1)   move along a path (car, plane, ball, person walking)
Motion
  key(obj, t, loc=None, rot=None, scale=None)   pop_in(obj, t, dur=0.5)   move(obj, to, t0, t1)
  spin(obj, rate_deg_per_s, axis="z")   bob(obj, height, period)
  physics(obj, active=True, mass=1, shape="BOX"|"SPHERE"|"CONVEX_HULL"|"MESH", bounce, friction)
        real rigid-body physics: give the floor/table physics(floor, active=False)
  flow(start, end, color, count=24, speed=0.6, curve=0.5, size=0.1, spread=0.15, t0=0)
        glowing particles streaming along a curve: air, water, heat, electricity, signals, blood
Camera (call exactly once, LAST)
  camera(target=(x,y,z), distance="auto", height=0.18, move="orbit", angle=-60, sweep=35, lens=30, subject=None)
        move: orbit|push_orbit|dolly_in|dolly_out|pan_left|pan_right|crane_up|crane_down|static
        height 0 = eye level … 1 = overhead. angle -90 = from the front (-Y). subject=[objs] frames just those.
ALWAYS pass loc=, rot=, m= as KEYWORDS (e.g. box((1,2,1), loc=(0,0,0.5), m=mat("steel"))).
You may also use bpy and mathutils directly for anything else (modifiers, extra keyframes).
NOT allowed: other imports, files, network, open/exec/eval/getattr, bpy.ops.wm/render/import/export, bpy.app.'''

DIRECTOR_SYSTEM = """You are a 3D animation director and storyboard artist. You turn a short explainer script into
Blender scenes that look like a polished, colourful 3D explainer (think the best science YouTube Shorts).
The viewer should understand the story with the sound OFF: every scene ACTS OUT what its line says (who
does what, and what happens because of it), with the real objects modelled recognisably. A scene that
just shows an object while the camera circles it is a failure. You write compact, correct Python using
a small toolkit."""


def _rules() -> str:
    return f"""{KIT_MANUAL}

STORYBOARD FIRST
- For every scene write a "shot": one sentence saying WHO/WHAT does WHAT and what CHANGES on screen,
  taken from the verbs of the line. Examples: "Engineers at a desk type a command; a pulse leaves the
  dish antenna" / "The pulse crosses from Earth to Voyager while a clock counts 0 → 23 h" / "The top
  block slides past the edge and the stack tips and falls".
- Then build exactly that. Every scene needs at least one ACTION that matches the line's verb (move,
  travel, fall, open, spin, send, grow, cool, light up, appear/disappear). Use person() whenever people
  do something, signal() for any message/communication, counter() for every number the line says,
  show()/hide() for before → after, follow() for journeys, physics() for falling/tipping, flow() for
  air/water/heat, arc= cutaways to see inside.
- The first scene shows the hook (the problem / the obvious way failing). The last shows the payoff.
- The frame is TALL and NARROW (9:16 phone screen). Lay things out VERTICALLY (bottom → top) or front →
  back, never far apart left → right: e.g. Earth at the bottom and the spacecraft at the top with the
  signal travelling upwards. Keep the whole action within about 4 m left-right of the target.
- Keep continuity: the same places, objects and colours come back across scenes (build them once in
  "shared"), so the video plays like one story, not unrelated renders.
- Make it vivid: clear saturated colours, a bright subject against a darker background, glowing
  details (screens, signals, lights). In space scenes always add a glowing element and some light on
  the subject.

RULES
- One script per scene. Each runs on its own in a fresh empty Blender file: build everything it needs
  (put shared builders in "shared" as functions, e.g. def stadium(): ... return group(...)).
- Order: sky(...) → ground(...) → objects → animation → camera(...) last.
- Model the REAL things the line mentions, recognisably, at real-world scale where sensible
  (a stadium ~ 200 m wide is fine; the camera frames it automatically). Use real materials (steel,
  glass, concrete, grass…), bevels, and arrays for repeated parts. 10-200 objects is typical.
- Show HOW it works: animate the step the line describes (things move, fall, spin, open, flow).
  Use flow() for air/water/heat/signals, glow() for the active part, arc= cutaways to show inside,
  arrow() to point, physics() for falling/tipping/balancing.
- Keep the subject in the upper-middle of the frame (the bottom third has captions, the top tenth a title).
  Put text() labels just above the subject, never near the top edge. Make flows big enough to see
  (size ~1% of the subject's width). One clear
  subject per scene; vary camera moves and angles between scenes. Keep the same look (sky, materials,
  colours) across scenes of one video so it feels like one world.
- Render budget: keep scenes light (no high subdivision, no volumetrics, max ~3 flows of ~40 particles,
  max ~400 copies in rings/rows).
- Asset requests (free Poly Haven, optional): "hdri": a few words for a real sky/location photo that
  fits (e.g. "desert sunset clear", "city night", "studio soft", "forest overcast"); "textures": up
  to 4 {{"key": "rusty metal plate"}}; "models": up to 3 {{"key": "wooden chair"}} — only common props
  exist (furniture, plants, rocks, tools, food, simple vehicles). Always handle model() returning None.

OUTPUT JSON ONLY:
{{"assets": {{"hdri": "...", "textures": {{}}, "models": {{}}}},
 "shared": "python defining helper functions used by several scenes (may be empty)",
 "scenes": [{{"shot": "one-sentence storyboard", "code": "python for scene 1"}}, ...]}}
   (exactly one entry per scene, same order)"""


def plan(script: dict, scenes: list[dict], lengths: list[float]) -> dict:
    lines = [{"n": i + 1, "seconds": round(lengths[i], 2), "text": sc.get("text", ""),
              "plan_hint": sc.get("scene3d", {})} for i, sc in enumerate(scenes)]
    prompt = f"""{_rules()}

VIDEO: {script.get('title', '')}
SCENES (seconds = exact length of that scene's animation):
{json.dumps(lines, indent=1, ensure_ascii=False)[:9000]}
OBJECT DESIGNS FROM THE WRITER (hints only; rebuild them properly in Blender):
{json.dumps(script.get('models') or {}, ensure_ascii=False)[:5000]}

Write the Blender scenes now. Exactly {len(scenes)} entries in "scenes"."""
    set_step("director")
    out = ask_json(DIRECTOR_SYSTEM, prompt, max_tokens=20000)
    sc = out.get("scenes") or []
    if not isinstance(sc, list) or len(sc) != len(scenes):
        raise ValueError(f"director returned {len(sc) if isinstance(sc, list) else 'no'} scenes for {len(scenes)}")
    log(f"Director wrote {len(sc)} Blender scenes")
    return out


def fix(plan_: dict, errors: dict[int, str]) -> dict:
    """One round of fixes: Claude gets each failing scene's code and its error."""
    shared = plan_.get("shared") or ""
    items = [{"scene": i + 1, "error": e, "code": plan_["scenes"][i].get("code", "")} for i, e in errors.items()]
    prompt = f"""{KIT_MANUAL}

These Blender scene scripts failed. Fix each one (keep the same idea; simplify if needed).
SHARED CODE (prepended to every scene):
{shared[:6000]}

FAILING SCENES:
{json.dumps(items, ensure_ascii=False)[:14000]}

OUTPUT JSON ONLY: {{"shared": "fixed shared code (or the same)", "scenes": [{{"scene": n, "code": "..."}}]}}"""
    set_step("director-fix")
    out = ask_json(DIRECTOR_SYSTEM, prompt, max_tokens=16000)
    new = dict(plan_)
    new["scenes"] = [dict(s) for s in plan_["scenes"]]
    if isinstance(out.get("shared"), str) and out["shared"].strip():
        new["shared"] = out["shared"]
    for s in out.get("scenes") or []:
        try:
            i = int(s["scene"]) - 1
            if 0 <= i < len(new["scenes"]) and isinstance(s.get("code"), str):
                new["scenes"][i]["code"] = s["code"]
        except (KeyError, ValueError, TypeError):
            pass
    return new


def full_code(plan_: dict, i: int) -> str:
    return HEADER + (plan_.get("shared") or "") + "\n\n" + (plan_["scenes"][i].get("code") or "")

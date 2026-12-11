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
You may also use bpy and mathutils directly for anything else (modifiers, extra keyframes).
NOT allowed: other imports, files, network, open/exec/eval/getattr, bpy.ops.wm/render/import/export, bpy.app.'''

DIRECTOR_SYSTEM = """You are a 3D animation director and technical artist. You turn a short explainer script into
Blender scenes that look like a polished, realistic 3D explainer (think high-quality YouTube Shorts
science animations). Every scene must SHOW exactly what its line says, with the real objects the
script talks about, modelled recognisably. You write compact, correct Python using a small toolkit."""


def _rules() -> str:
    return f"""{KIT_MANUAL}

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
 "scenes": [{{"code": "python for scene 1"}}, ...]}}   (exactly one entry per scene, same order)"""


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

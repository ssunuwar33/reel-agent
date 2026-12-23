"""The director: Claude Code writes a short Blender script for every scene of an approved script."""
import json
from pathlib import Path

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
  three_point(subject, strength=1)   cinematic key (warm, 45 deg) + soft cool fill + rim spot from behind around the
        hero object(s); use it for studio/indoor/night/space scenes and hero close-ups (outdoors the sun does the key)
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
  text(body, size, loc, m)   3D text: ONLY for words that physically exist in the world (a sign, a number
        painted on a road). Explanation labels and numbers go in the scene's "labels" list instead (see LABELS).
  model(key, loc, rot, size)  a READY-MADE model by key: the real downloaded / Sculta-built ones listed under
        "READY MODELS", or a Poly Haven model you requested in assets.models. size = its real largest side in
        metres; it stands on the ground at loc. Returns ONE handle (move/spin/drop/pop_in it), or None if it
        isn't available (then build that object yourself).
  part(handle, name) → list of its movable parts whose name contains name (part(van, "wheel") → 4 wheels:
        spin them with key(w, t, rot=(deg, 0, 0)); part(jar, "lid") to lift a lid)
Real photos (only those listed as FREE TO SHOW; each may be missing → returns None / plain colour)
  photo_material(key, rough=0.6, emit=0)   wrap a real photo on a model (Earth map on a sphere, a facade on a box)
  backdrop(key, distance=40)   a real photo (skyline, landscape) on a big card far behind the scene
  screen(text_, ..., image=key)   show a real photo on a screen
  fog(height=1.2, size=60, density=0.5, color)   cheap ground fog/mist (NEVER use real volumes/smoke: too slow)
Arranging
  group(name, *objs) → one handle to move/rotate/scale together    copy(obj, loc, rot, scale)
  ring_of(obj, count, radius, z=None, squash=1, face_center=True, start=0, arc=360)  (seats, bolts, blades)
  row_of(obj, count, step=(dx,dy,dz))       obj.scale = (sx, sy, sz) to squash circles into ovals
Storytelling (use these to ACT OUT what the line says)
  screen(text_, loc, size=(1.6,0.9), rot=0, color, text_color)   glowing monitor/phone/display with short text
  signal(start, end, t0, dur, color, size=0.2, arc=0)   a glowing pulse travelling A→B (radio, message, data, a throw)
  counter(...)   don't use: numbers that count go in the scene's "labels" list with "count" (crisp, flat)
  show(obj, t) / hide(obj, t)   make something appear / disappear at time t (before → after)
  follow(obj, points, t0, t1)   move along a path (car, plane, ball, person walking)
People (REAL-LOOKING dressed humans; only when a person is listed under READY MODELS)
  person(loc, pose="stand", gender="female"|"male", age=30, skin="light"|"medium"|"dark", build="average",
         outfit="casual"|"work"|"suit"|"sport", rot=0, look_up=0, look_at=None, point_at=None) → ONE handle
        pose: stand idle talk point wave cheer think shrug hold hold_one walk sit type crouch look_up, or a
        timeline [(0, "stand"), (1.6, "point")] so the pose changes ON the beat. They face -Y (the front
        camera); feet on the ground at loc. Real height ~1.6-1.8 m: frame them with camera(subject=[p, ...]).
  hand(p, "R"|"L")   the palm: parent a held thing to it (cup.parent = hand(p)) or close_up(hand(p)) for a
        hand doing something (a hand near the fridge, a hand sprinkling salt).
Motion
  key(obj, t, loc=None, rot=None, scale=None)   pop_in(obj, t, dur=0.5)   move(obj, to, t0, t1)
  spin(obj, rate_deg_per_s, axis="z")   bob(obj, height, period)
  physics(obj, active=True, mass=1, shape="BOX"|"SPHERE"|"CONVEX_HULL"|"MESH", bounce, friction)
        real rigid-body physics: give the floor/table physics(floor, active=False)
  flow(start, end, color, count=24, speed=0.6, curve=0.5, size=0.1, spread=0.15, t0=0)
        glowing particles streaming along a curve: air, water, heat, electricity, signals, blood
Effects (what a 3D artist adds ON TOP of real models; use them exactly as each item's recipe says)
  xray(obj, color="#9fdcff")   see-through look (faint body, bright edges) to show what's inside a fridge, an
        engine, a body: FAST and clear. Never glass for see-through views (very slow, washed out).
  planet(key, radius, loc, spin=12, atmosphere=None)   a real globe from a ready map (Earth, Moon, Mars…)
  trail(obj, kind="fire"|"glow", length=12, size=None, t0, t1)   a trail following a MOVING object: a burning
        shooting star / meteor / re-entry ("fire": white-hot head → orange → red), a glowing streak ("glow").
        Animate obj FIRST (move/follow), then call trail(obj).
  tail(obj, away=(x, y, z), length=4)   a comet's glowing gas + dust tails pointing `away` (from the Sun)
  smoke(loc, t0, t1, kind="smoke"|"steam"|"dust", rate=5, rise=1.2, size=0.25)   rising puffs that grow and fade
  steam(loc, t0, t1, size=0.12)          white steam (kettle, hot cup, boiling water)
  sparks(loc, t0, count=18, color, speed=2.5, every=0)   a burst of glowing sparks (impact, welding, breaking up)
  flame(loc, size=0.3, t0, t1)           a flickering flame (candle, burner, campfire; rotate for a rocket)
  drops(center, area=(w, d), t0, t1, count=40, speed=7)   falling drops (rain; tiny area = a dripping tap)
  splash(loc, t0, count=14, size=1)      water splashing up and out
  lightning(start, end, t0, flashes=2)   a jagged bolt with a flash of light
  light_rays(start, end, count=5, color) soft beams of light (sunlight through air or a window, a torch)
Camera (call exactly once, LAST)
  camera(target=None, distance="auto", height=0.18, move="orbit", angle=-60, sweep=35, lens=30, subject=None)
        subject=[obj or model handle] aims at and frames that subject (target only to aim somewhere else).
        If the subject TRAVELS (drives off, rolls away, flies), the camera follows it automatically.
        move: orbit|push_orbit|dolly_in|dolly_out|pan_left|pan_right|crane_up|crane_down|static
        height 0 = eye level … 1 = overhead. angle -90 = from the front (-Y). subject=[objs] frames just those.
        "auto" framing keeps the subject inside the phone's SAFE ZONE (10-90% width, 30-80% height from the top; the label strip sits above).
  close_up(obj_or_list)   what the automatic close-up angle shows. Scenes longer than ~2.5 s are cut into 2-3
        camera angles automatically (wide → close-up → wide from the other side; see "cuts" per scene):
        pick the detail that matters for the line (the part that moves, the nozzle, the gear) — call it
        before camera(). Labels that would be cut off in a close-up are hidden for that shot automatically.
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
  travel, fall, open, spin, send, grow, cool, light up, appear/disappear). When a READY person is listed,
  people act it out (person(...) pushes, points, looks up, holds); without one, show it through the object
  (the bike gets pushed in from off-frame and rolls); signal() for any message/communication, a "count" label for every number the line says,
  show()/hide() for before → after, follow() for journeys, physics() for falling/tipping, flow() for
  air/water/heat, arc= cutaways to see inside.
- The first scene shows the hook (the problem / the obvious way failing) AS DRAMATIC MOTION FROM THE VERY
  FIRST FRAME: something already snapping, collapsing, bursting, tipping, crashing or shooting across, with
  a fast camera move (push_orbit / dolly_in / crane_down). No slow build-up, no pop_in from nothing at the
  start of scene 1: the viewer decides to stay or swipe in the first second. The last shows the payoff.
- 2-SECOND RULE: long scenes get extra camera angles automatically at the times in "cuts". Make sure
  something visibly changes in each part (an action continues or a new detail starts at each cut) and
  call close_up(...) on the detail worth seeing up close.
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
- CONTRAST: phones need it. No near-white floors or walls (they wash out the picture and the white captions):
  use mid-tone or darker grounds/backdrops, or a real sky photo, and keep the hero object clearly lighter or
  darker than what's behind it.
- When a scene shows several objects (two bikes, a car and a truck), keep them close together (within about
  2-3 of their own lengths) so each is big enough to read on a phone; don't spread them across a huge floor.
- A FULL, BELIEVABLE SET, never a bare floor: real ground (texture or a fitting material: road, grass, sand,
  wood floor, lab bench), a horizon or backdrop that fits the place (sky(...) with a matching kind, hills,
  a wall, a city photo backdrop), and 2-5 props that say where we are: plain set dressing (kerb and road
  lines, a wall, a table edge) or real props as models (request trees, rocks, lamp posts, benches in
  assets.models). Keep the props simple so the hero object stays the star.
- ON THE BEAT: use each scene's "beats". Every action, label and counter happens ON the word that names it:
  the bike starts to lean at lean@…, the front wheel turns at steers@…, a label pops in when its words are
  spoken (never before), a counter counts 5→8 while "five to eight" is said. Nothing important happens in
  silence before its word.
- ACT OUT EVERY VERB: if the line says something leans, steers, falls, spins, rolls, opens, flows, cancels,
  pushes or swings, THAT OBJECT VISIBLY DOES IT (rotate it, move it, spin or turn its part with part(...)).
  Never show it standing still with an arrow pointing at it; arrows and labels only support the motion.
  Two things moving in opposite directions → both visibly spin/move opposite ways.
- REAL THINGS ARE NEVER BUILT FROM SHAPES. Anything a viewer would recognise as a real thing (people, hands,
  animals, vehicles, machines, tools, food, furniture, products, plants) comes ONLY from READY MODELS (people
  from person(...)). Shapes (box, cyl, sphere…) are only for: arrows, flow lines, diagram pieces, cutaway
  slices, and plain set dressing (ground, walls, kerbs, road lines, a plain table top) — and set dressing
  always gets a REAL SURFACE: mat("wood"), mat("concrete"), mat("brick"), mat("steel"), mat("fabric"),
  mat("marble"), mat("tiles"), mat("plaster")… are real photo-scanned surfaces, never flat colours. Use plain
  hex colours only for arrows, flows and diagram pieces. If a real thing has no ready model, plan the scene
  WITHOUT it: keep it off-frame and show its effect (the bike rolls in as if pushed; the broom tips and is
  caught from below the frame edge), or show a different real thing that has a model. Never fake it.
  The one exception: big man-made structures made of geometric parts (a building, stadium, tower, bridge,
  dam, spacecraft, satellite) may be modelled carefully from the reference photos when no ready model exists.
  Never people, hands, animals, plants, food, vehicles or tools.
- THE WHOLE OBJECT, NEVER A LONE PART: show a part working ON the whole object (the front wheel turning on
  the whole bike, the lid opening on the whole jar). A part floating alone in an empty room is not
  understood. For detail, use close_up(...) on the part of the whole object.
- ONE PLACE: all scenes happen in the same place with the same sky, ground and light (build it once in
  "shared"), unless the line itself moves somewhere else. A comparison (the broom on a hand) happens in that
  same place too, not in a different studio. No bright white studios in the middle of a video.
- LABELS are NOT built in Blender. Each scene has a "labels" list that is drawn flat and sharp on top of
  the video, in a fixed strip just under the title (22-30% from the top), one at a time:
  {{"text": "Front wheel turns", "at": 1.4, "until": 3.2}}  or  {{"count": [5, 8], "suffix": " m/s", "at": 2.0,
  "until": 3.5}}  (times in that scene's own seconds, taken from "beats": a label appears ON its word, never
  before). 1-3 plain words the voice is saying, no jargon, no numbers the voice doesn't say. At most ONE per
  scene and about 4 in the whole video: only the key words of the explanation, most scenes have none. Keep the subject below that strip (the camera does this for you).
- BIG, CLOSE, OBVIOUS: the object doing the action fills about half the screen. Film the key motion from the
  angle where it is obvious: a lean or tip side-to-side from the FRONT or BEHIND, a steering wheel/handlebar
  turn from ABOVE (top-down), a fall from the side, inside parts with a cutaway. Make the key motion slow and
  a little exaggerated (at least 1.2 s, bigger than real) so nobody can miss it. Give context: a close-up of a
  part still shows enough of the whole object to know what it is.
- EVERYDAY COMPARISON: when the line compares to something everyday (a broom balanced on a hand, a ball on a
  slope, water drying off a wet hand), SHOW that thing actually happening, simply and clearly, then the real
  object doing the same. Never a photo or a screen() of it instead.
- RECIPES: every item under READY MODELS comes with its recipe (real look, base model, effects). Build it the way
  the recipe says: the comet is its rock model + tail(...); a shooting star is its small-rock model moving fast
  + trail(rock, "fire"); a kettle + steam(...). "EFFECT ONLY" items are made from effects alone. Items with
  "NO REAL MODEL FOUND" are kept off-frame (or only their effect shows), never built from shapes — and the
  line that names one is RE-STAGED with the ready things (show what it does to them: the car sliding on the
  shiny road, not an empty grey "film"). Never an empty, near-empty or plain-panel frame.
- SHOW SITUATIONS, NOT WORDS: ask "what would this look like in real life?" before choosing what to show.
  "Your eyes see blue" = a person looking up at the sky, or the view FROM their eyes (camera on the ground
  looking up into a real sky) — never a giant eyeball. "Your hand feels the heat" = a hand near the back of
  the fridge. Body parts (eye, hand, ear, brain, heart) appear only as part of a person in a real moment,
  never as giant separate organs, unless the topic is how that organ works. With a ready person, show them
  doing it (person(..., pose="look_up")); with none, use the person's point of view: the camera IS their eyes.
- INVISIBLE THINGS AS FLOWS WITH DIRECTION: heat, cold, air, light, sound, electricity, pressure, a force are
  shown with flow(...) streams or arrow(...)s that TRAVEL along their real path, big enough to read on a phone
  (heat red/orange, cold blue, air pale blue/white, light in its colour): heat streams from the food into the
  pipes and out of the back; air arrows press down on the lid. Never big see-through balls, glows or loose
  dots as the explanation.
- THE RIGHT STAGE AND SCALE: things stay their real size in a real place. Sky, sun, light and weather topics
  happen under a real sky (sky photo + horizon, the camera on the ground looking up or across a landscape);
  the Sun is far away in the sky, never a ball sitting over the grass; Earth or its air only in a space scene.
- KEEP THE ACTION IN FRAME: the tool doing the action (the spoon, the water from the tap, the rubber band)
  must be clearly visible: close_up([object, tool]) together, never so close that the object fills the whole
  screen. Things enter from the sides or from below, never down from the top (the title sits there).
- THE THING BEING TALKED ABOUT FILLS THE SHOT: whenever the voice names a thing, that thing is the shot's
  subject and is BIG: at least a third of the frame height (camera(subject=[thing]) or close_up(thing)).
  Food and small objects are filmed close on their plate, hand or table, never as small specks in a wide
  room; a wide shot is only for a moment of "where are we". A person is framed whole (head to feet) or on
  purpose from the waist up, never cut by the frame edge at the head; their face and hands stay visible.
- VARIETY: never two scenes in a row with the same set-up and angle; mix wide, close, top-down, front, cutaway.
- READY MODELS beat shapes: whenever a scene shows a real object that has a ready model, use model(...)
  for it (at its real size, standing on the ground, front turned toward the camera; check rot in the
  preview) and animate it: drive it, drop it, spin it, cut it open with labels, use part() for wheels,
  lids, blades. Keep shapes for arrows, flows, labels, cutaways and abstract ideas.
- SAFE ZONE: phones cover the edges with buttons and text. Keep every key object, action and label inside
  10-90% of the width and 30-80% of the height (from the top); the title and label strip sit above that and the
  captions in the lower part. camera(distance="auto") does this for you; with a fixed distance it's on you.
  Make flows big enough to see
  (size ~1% of the subject's width). One clear
  subject per scene; vary camera moves and angles between scenes. Keep the same look (sky, materials,
  colours) across scenes of one video so it feels like one world.
- MODEL FROM THE REFERENCE PHOTOS (only for big geometric structures with no ready model, see above): match their real
  silhouette, proportions, characteristic parts and colours (e.g. the Burj Khalifa's Y-shaped base and
  stepped setbacks tapering to a spire; Voyager's big white dish, ten-sided bus and long booms). Build
  them in "shared" with enough detail to be recognised instantly (often 20-80 parts), and reuse them.
- Render budget: keep scenes light (no high subdivision, no volumetrics, max ~3 flows of ~40 particles,
  max ~400 copies in rings/rows).
- Asset requests (free Poly Haven, optional): "hdri": a few words for a real sky/location photo that
  fits THE PLACE IN THE STORY (e.g. "park road sunny", "desert sunset clear", "city night", "studio soft",
  "forest overcast"); never something odd for the topic (no cemeteries, churches, snow or interiors unless the
  story is there); "textures": up
  to 4 {{"key": "rusty metal plate"}}; "models": up to 3 {{"key": "wooden chair"}} — only common props
  exist (furniture, plants, rocks, tools, food, simple vehicles). Always handle model() returning None.

OUTPUT JSON ONLY:
{{"assets": {{"hdri": "...", "textures": {{}}, "models": {{}}}},
 "shared": "python defining helper functions used by several scenes (may be empty)",
 "scenes": [{{"shot": "one-sentence storyboard", "code": "python for scene 1",
             "labels": [{{"text": "Front wheel turns", "at": 1.4, "until": 3.2}}]}}, ...]}}
   (exactly one entry per scene, same order; "labels" may be [])"""


def _ref_text(refs: list[dict] | None, shown: list[str]) -> str:
    if not refs:
        return "(no reference photos available: model from your knowledge)"
    out = []
    for it in refs:
        imgs = it.get("images") or []
        names = [Path(c["path"]).name for c in imgs if c["path"] in shown]
        free = any(c.get("free_to_show") for c in imgs)
        out.append(f"- {it['key']} ({it['use']}; scenes {it.get('scenes')}): look for {it.get('look_for', '')}. "
                   f"Photos: {', '.join(names) or 'none found'}."
                   + (f" FREE TO SHOW as photo('{it['key']}')." if free else " Reference only (do not show it)."))
    return "\n".join(out)


def plan(script: dict, scenes: list[dict], lengths: list[float], refs: list[dict] | None = None,
         images: list[str] | None = None, cuts: list[list[float]] | None = None, models: str = "") -> dict:
    lines = [{"n": i + 1, "seconds": round(lengths[i], 2), "text": sc.get("text", ""), "beats": sc.get("_beats", ""),
              "cuts": (cuts[i] if cuts else []), "plan_hint": sc.get("scene3d", {})} for i, sc in enumerate(scenes)]
    prompt = f"""{_rules()}

VIDEO: {script.get('title', '')}
SCENES (seconds = exact length of that scene's animation; cuts = seconds where it switches camera angle;
beats = when each word is spoken, as word@seconds in that scene's own time):
{json.dumps(lines, indent=1, ensure_ascii=False)[:9000]}
REFERENCE PHOTOS (look at them; image files are listed at the end):
{_ref_text(refs, images or [])}
OBJECT DESIGNS FROM THE WRITER (rough hints only; the photos win):
{json.dumps(script.get('models') or {}, ensure_ascii=False)[:3000]}
READY MODELS (real, detailed models of the real objects: USE THESE with model(...). A real thing that is NOT
in this list must not be built from shapes (except big geometric structures, see the rules): keep it off-frame
and show its effect, or show something else):
{models or "(none this time: show only what can be shown without faking real things — set dressing, arrows, flows, cutaways — and keep real things off-frame)"}

Write the Blender scenes now. Exactly {len(scenes)} entries in "scenes"."""
    set_step("director")
    out = ask_json(DIRECTOR_SYSTEM, prompt, max_tokens=24000, images=images or None)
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


VERIFY_SYSTEM = """You check whether fixes really worked. You only trust what you SEE in the new test frames,
never what the fix notes say was done."""


def verify_fixes(scenes: list[dict], plan_: dict, previews: dict[int, str], notes: str) -> dict[int, str]:
    """After the art review changed scenes: look at the NEW test frames and say which problems are still there.
    → {scene_index: what is still wrong} (empty = every fix really shows)."""
    if not previews:
        return {}
    items = [{"scene": i + 1, "line": scenes[i].get("text", ""), "shot": plan_["scenes"][i].get("shot", ""),
              "new_test_frames": Path(p).name} for i, p in sorted(previews.items())]
    prompt = f"""The art reviewer found these problems and says it fixed them:
{notes[:2500]}

Here are the NEW test frames (start | middle | end) of the scenes it changed:
{json.dumps(items, ensure_ascii=False)}

For each scene, look at its new frames and answer: is the problem it named really gone, and does the frame now
clearly show what the line says, with the named thing BIG (at least a third of the frame height, not specks)
and every person whole (not cut off at the head)? Judge only what you can see.
OUTPUT JSON ONLY: {{"scenes": [{{"scene": n, "fixed": true, "still_wrong": "short, empty if fixed"}}]}}"""
    set_step("director-verify")
    out = ask_json(VERIFY_SYSTEM, prompt, max_tokens=1500, images=[previews[i] for i in sorted(previews)])
    bad = {}
    for x in out.get("scenes") or []:
        try:
            i = int(x["scene"]) - 1
            if i in previews and x.get("fixed") is False:
                bad[i] = str(x.get("still_wrong") or "the problem is still visible")[:200]
        except (KeyError, TypeError, ValueError):
            pass
    return bad


def full_code(plan_: dict, i: int) -> str:
    return HEADER + (plan_.get("shared") or "") + "\n\n" + (plan_["scenes"][i].get("code") or "")


REVIEW_SYSTEM = """You are the art director checking test renders of a 3D explainer against its storyboard and the
real reference photos. You are strict about two things: does each frame clearly SHOW what its line says, and do
the key objects look like the real thing? You fix problems by editing the Blender code."""


def review(plan_: dict, scenes: list[dict], previews: dict[int, str], refs: list[dict] | None,
           ref_images: list[str], slow: dict[int, float], focus: dict[int, str] | None = None) -> dict:
    """One look-and-fix round: Claude sees each scene's test frame next to the reference photos and returns
    corrected code for the scenes that need it (and lighter versions of scenes that are too slow)."""
    shown = list(previews.values()) + [p for p in ref_images if p not in previews.values()]
    shown = shown[:20]
    items = []
    for i, sc in enumerate(scenes):
        items.append({"scene": i + 1, "line": sc.get("text", ""), "beats": sc.get("_beats", ""),
                      "shot": plan_["scenes"][i].get("shot", ""), "labels": plan_["scenes"][i].get("labels", []),
                      "test_frame": Path(previews[i]).name if i in previews else "(no preview)",
                      "too_slow": f"estimated {slow[i]:.0f}s to render: make it at least 2x lighter" if i in slow else ""})
    focus_txt = ""
    if focus:
        focus_txt = ("\nSECOND LOOK — after your last fix, these scenes STILL have the problem (checked on the new test "
                     "frames). Fix ONLY these scenes, and make sure the fix really shows on screen:\n"
                     + "\n".join(f"- scene {i + 1}: {why}" for i, why in focus.items()) + "\n")
    prompt = f"""{KIT_MANUAL}
{focus_txt}
Look at every test frame (small, low quality is expected) and the reference photos. For each scene decide:
1. Does the frame clearly show what the line says (the action, not just an object)? Is the subject in frame,
   lit, not cut off, not hidden behind something? SIZE: is the thing the voice names at least a third of the
   frame height in ALL three stills? Small specks or blobs = fix the camera (close_up / subject) at once.
   Is any person cut off at the head or shown as a sliver at the edge? Frame them whole or waist-up.
2. Do the key objects look like the real thing in the photos (silhouette, proportions, parts, colours)?
2a. ACTING: for every verb in the line (leans, steers, falls, spins, opens, cancels…) is that object
   VISIBLY doing it across the strip (start | middle | end)? A still object with an arrow does not count:
   rewrite the scene so the object moves, timed on its word in "beats" (labels and counters too: never
   before their word). NEVER replace a READY MODEL with shapes: if a ready model looks wrong, fix its rot,
   size, position or camera, don't rebuild it. Is ANY real thing (person, hand, animal, vehicle, tool…) built from shapes? Remove it
   and show the scene without it (off-frame), or use its ready model. Is a part shown alone instead of on the
   whole object? Is the place different from the other scenes? Fix those. Is the object doing it big, and filmed from the angle
   where the motion is obvious (lean from front/behind, steering from above)? If not, fix the camera.
   Are invisible things (heat, air, light) shown as travelling flows/arrows, not blobs? Is the tool doing the
   action clearly visible? Is everything at its real size in a real place (no Sun on the lawn, no giant
   eyeball)? Does anything sit behind the title at the top? Fix those.
   Labels: 1-3 plain words, on their word, the voice says them; fix "at"/"until" or the text if not.
2b. MOTION: each test image is a STRIP of three stills (start | middle | end). The subject must be in frame
   in ALL three. If a frame is empty, or the subject drives/rolls/flies out of the frame, fix it: give the
   camera subject=[that object] (the camera then follows a travelling subject automatically) or keep the
   move inside the frame. Text labels must not sit at the very top (the title card is there) or off a side.
3. READY MODELS: does each model(...) look right: the real thing at a believable size next to the rest,
   standing on the ground (not floating, not sunk), facing a sensible way? Fix loc/rot/size if not.
   If a scene builds a real object from shapes although a ready model exists, switch it to model(...).
3b. SAFE ZONE: is everything important inside 10-90% of the width and 30-80% of the height (from the top)?
   Nothing key at the very top, bottom or sides (the app's buttons cover those).
4. Scene 1 only: is it already dramatic motion in its first frame (snapping, collapsing, bursting, tipping)?
   If it starts calm, empty or with things popping in from nothing, rewrite it to start mid-action.
5. If "too_slow" is set: fewer objects/copies/particles, no glass, simpler shapes.
Only rewrite scenes that need it; leave good scenes out. Keep the same story and camera idea.

REFERENCES:
{_ref_text(refs, ref_images)}

SCENES:
{json.dumps(items, ensure_ascii=False, indent=1)[:6000]}

SHARED CODE (prepended to every scene):
{(plan_.get('shared') or '')[:9000]}

SCENE CODE:
{json.dumps([{'scene': i + 1, 'code': s_.get('code', '')} for i, s_ in enumerate(plan_['scenes'])], ensure_ascii=False)[:14000]}

OUTPUT JSON ONLY: {{"notes": "one line per scene: what is wrong or ok",
 "shared": "corrected shared code, or empty string if unchanged",
 "scenes": [{{"scene": n, "code": "full corrected code for that scene",
             "labels": [optional corrected labels list, same format]}}]}}"""
    set_step("director-review")
    out = ask_json(REVIEW_SYSTEM, prompt, max_tokens=24000, images=shown)
    if out.get("notes"):
        log("Art review: " + str(out["notes"])[:600].replace("\n", " | "))
    new = dict(plan_)
    new["_notes"] = str(out.get("notes") or "")
    new["scenes"] = [dict(x) for x in plan_["scenes"]]
    if isinstance(out.get("shared"), str) and out["shared"].strip():
        new["shared"] = out["shared"]
    changed = []
    for x in out.get("scenes") or []:
        try:
            i = int(x["scene"]) - 1
            if 0 <= i < len(new["scenes"]) and isinstance(x.get("labels"), list):
                new["scenes"][i]["labels"] = x["labels"]
            if 0 <= i < len(new["scenes"]) and isinstance(x.get("code"), str) and x["code"].strip():
                new["scenes"][i]["code"] = x["code"]
                changed.append(i)
        except (KeyError, ValueError, TypeError):
            pass
    new["_changed"] = changed
    return new

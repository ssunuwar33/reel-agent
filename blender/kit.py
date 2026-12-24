"""Reel Agent Blender toolkit: short, safe building blocks for Claude-written scene scripts.

A scene script looks like:

    import kit
    from kit import *            # box, cyl, sphere, mat, sky, ground, camera, flow, ...
    sky("sunset")
    ground("sand")
    st = stadium_bowl = cyl(r=5, h=1.4, hollow=0.6, m=mat("concrete"))
    ...
    camera(target=(0, 0, 1), distance="auto", move="orbit")

Everything is in metres, Z is up, times are in SECONDS. The runner calls kit.init(...) before the
script and kit.finish() + kit.render_frames(...) after it.
"""
import math
import sys
import random

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Euler, Matrix, Vector

FPS = 15
DURATION = 4.0
ASSETS = {"hdri": None, "textures": {}, "models": {}, "photos": {}}
_budget = {"particles": 0, "copies": 0}
MAX_PARTICLES, MAX_COPIES = 260, 700
_cam = None
_cam_info = {}       # how the main camera was set up (used to add the second camera angles)
_close = None        # what the close-up angle should show (set by close_up())
_shots = []          # [(camera, start_s, end_s)] once finish() has added the extra angles
_labels = []
_actors = []        # the real things a scene is about (model() / person() / planet()): the camera's default subject
_sky_kind = "day"
_physics = False
_rng = random.Random(1)


# ── setup ────────────────────────────────────────────────────────────────────
def init(duration=4.0, fps=15, res=(540, 960), samples=6, seed=1, assets=None, bloom=True):
    global FPS, DURATION, ASSETS, _cam, _labels, _physics, _rng, _cam_info, _close, _shots, _actors, _sky_kind
    FPS, DURATION = int(fps), float(duration)
    ASSETS = {"hdri": None, "textures": {}, "models": {}, "photos": {}, "cuts": [], **(assets or {})}
    _cam, _labels, _physics, _rng = None, [], False, random.Random(seed)
    _cam_info, _close, _shots, _actors, _sky_kind = {}, None, [], [], "day"
    _budget.update(particles=0, copies=0)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = int(samples)
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces, sc.cycles.diffuse_bounces, sc.cycles.glossy_bounces = 4, 2, 2
    sc.cycles.transmission_bounces, sc.cycles.volume_bounces = 4, 0
    sc.cycles.use_fast_gi = True
    sc.render.use_persistent_data = True
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = res[0], res[1], 100
    sc.render.fps = FPS
    sc.frame_start, sc.frame_end = 1, max(2, round(DURATION * FPS))
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.exposure = max(-2.0, min(3.0, float(ASSETS.get("exposure", 0) or 0)))   # set from the preview
    try:
        sc.view_settings.look = "AgX - Punchy"      # livelier colour and contrast than plain AgX
    except TypeError:
        pass
    if bloom:
        _bloom(sc)
    sc.render.image_settings.file_format = "PNG"
    sc.render.film_transparent = False
    sc.world = bpy.data.worlds.new("World")
    random.seed(seed)
    lite = int(ASSETS.get("lite", 0) or 0)
    if lite:                                         # a scene too slow to render: same scene, lighter settings
        ASSETS["model_faces"] = int(int(ASSETS.get("model_faces", 150000)) / (2 if lite == 1 else 4))
        sc.cycles.max_bounces, sc.cycles.diffuse_bounces, sc.cycles.glossy_bounces = 3, 1, 1
        sc.cycles.transmission_bounces = 2 if lite == 1 else 1
        sc.cycles.transparent_max_bounces = 4 if lite == 1 else 3
        sc.cycles.caustics_reflective = sc.cycles.caustics_refractive = False
        sc.cycles.blur_glossy = 1.0
        sc.render.use_simplify = True
        sc.render.simplify_subdivision_render = 1 if lite == 1 else 0
        try:
            sc.cycles.texture_limit_render = "1024" if lite == 1 else "512"
        except TypeError:
            pass


def _lighten(sc):
    """Heavy scene (ASSETS["lite"]): keep the sun and the strongest few lamps, so night streets with many
    lamps render in time. The look stays the same; only lights that barely add anything go."""
    lite = int(ASSETS.get("lite", 0) or 0)
    if not lite:
        return
    lamps = [o for o in sc.objects if o.type == "LIGHT" and o.data.type != "SUN"]
    keep = 4 if lite == 1 else 2
    for o in sorted(lamps, key=lambda o: -float(getattr(o.data, "energy", 0)))[keep:]:
        bpy.data.objects.remove(o, do_unlink=True)
    for o in sc.objects:
        for m in getattr(o, "modifiers", []):
            if m.type == "SUBSURF":
                m.render_levels = min(m.render_levels, 1 if lite == 1 else 0)


def _bloom(sc, strength=0.45):
    """Soft glow around bright things (screens, lights, glowing parts) via the compositor."""
    try:
        ng = bpy.data.node_groups.new("Bloom", "CompositorNodeTree")
        rl = ng.nodes.new("CompositorNodeRLayers")
        gl = ng.nodes.new("CompositorNodeGlare")
        gl.inputs["Type"].default_value = "Bloom"
        gl.inputs["Quality"].default_value = "Medium"
        gl.inputs["Strength"].default_value = strength
        gl.inputs["Threshold"].default_value = 1.0
        out = ng.nodes.new("NodeGroupOutput")
        ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        ng.links.new(rl.outputs["Image"], gl.inputs["Image"])
        ng.links.new(gl.outputs["Image"], out.inputs[0])
        sc.compositing_node_group = ng
    except Exception:
        pass


def frames(t):
    """Seconds → frame number."""
    return 1 + round(max(0.0, float(t)) * FPS)


# ── materials ────────────────────────────────────────────────────────────────
PRESETS = {
    "concrete": dict(color="#9a9a96", rough=0.85), "asphalt": dict(color="#2b2b2c", rough=0.9),
    "steel": dict(color="#c9ccd1", rough=0.28, metal=1.0), "aluminium": dict(color="#e3e5e8", rough=0.2, metal=1.0),
    "chrome": dict(color="#f2f2f2", rough=0.05, metal=1.0), "gold": dict(color="#e6b54a", rough=0.2, metal=1.0),
    "copper": dict(color="#c8714a", rough=0.25, metal=1.0), "iron": dict(color="#5c5f63", rough=0.6, metal=1.0),
    "glass": dict(color="#ffffff", rough=0.02, glass=1.0), "water": dict(color="#3d8fb8", rough=0.05, glass=0.9),
    "ice": dict(color="#d6f1ff", rough=0.1, glass=0.7), "plastic": dict(color="#e63946", rough=0.4),
    "rubber": dict(color="#1d1d1f", rough=0.9), "wood": dict(color="#9c6b3f", rough=0.6),
    "grass": dict(color="#3b8a2e", rough=0.9), "sand": dict(color="#d9b77e", rough=0.95),
    "snow": dict(color="#f4f8fb", rough=0.7), "rock": dict(color="#7d7469", rough=0.9),
    "brick": dict(color="#a0442c", rough=0.85), "fabric": dict(color="#3a5a8c", rough=0.95),
    "paper": dict(color="#f5f1e8", rough=0.9), "skin": dict(color="#d9a07a", rough=0.55),
    "white": dict(color="#f2f2f2", rough=0.5), "black": dict(color="#111111", rough=0.5),
    "screen": dict(color="#0d1b2a", rough=0.15, emit="#4cc9f0", emit_strength=1.5),
    "marble": dict(color="#e6e2da", rough=0.25), "tiles": dict(color="#d9d6cf", rough=0.35),
    "plaster": dict(color="#d8d2c6", rough=0.9), "leather": dict(color="#5a3825", rough=0.55),
    "carpet": dict(color="#6b5b4b", rough=1.0), "granite": dict(color="#6d6a66", rough=0.4),
    "dirt": dict(color="#6b5038", rough=0.95), "mud": dict(color="#4a3a2a", rough=0.7),
    "gravel": dict(color="#8b8580", rough=0.95), "bark": dict(color="#5b4636", rough=0.95),
    "cardboard": dict(color="#b48a5a", rough=0.85), "ceramic": dict(color="#f1efe9", rough=0.15),
    "rust": dict(color="#8a4a2b", rough=0.8, metal=0.3), "painted_metal": dict(color="#4f6d7a", rough=0.4, metal=0.6),
}
# presets that get a real photo-scanned surface (Poly Haven, CC0) when one was fetched for this reel
SURFACES = {"wood", "concrete", "asphalt", "brick", "rock", "sand", "grass", "snow", "fabric", "iron", "steel",
            "marble", "tiles", "plaster", "leather", "carpet", "granite", "dirt", "mud", "gravel", "bark",
            "cardboard", "rust", "paper", "aluminium", "painted_metal"}
NO_DETAIL = {"glass", "water", "ice", "screen", "chrome", "white", "black"}
_mats = {}


def _rgb(c):
    if isinstance(c, (list, tuple)):
        return tuple(float(x) for x in c[:3])
    c = str(c).lstrip("#")
    if len(c) != 6:
        return (0.8, 0.8, 0.8)
    srgb = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in srgb)   # sRGB → linear


def mat(kind="white", color=None, rough=None, metal=None, glass=None, emit=None, emit_strength=None,
        alpha=None, texture=None):
    """A material. kind = a preset name (see PRESETS) or a hex colour. texture = a Poly Haven texture key."""
    base = dict(PRESETS.get(kind, {})) if isinstance(kind, str) and not str(kind).startswith("#") else {}
    if isinstance(kind, str) and str(kind).startswith("#"):
        base["color"] = kind
    for k, v in dict(color=color, rough=rough, metal=metal, glass=glass, emit=emit,
                     emit_strength=emit_strength, alpha=alpha).items():
        if v is not None:
            base[k] = v
    key = repr(sorted(base.items())) + repr(texture)
    if key in _mats:
        return _mats[key]
    m = bpy.data.materials.new(f"m{len(_mats)}")
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*_rgb(base.get("color", "#cccccc")), 1)
    b.inputs["Roughness"].default_value = float(base.get("rough", 0.5))
    b.inputs["Metallic"].default_value = float(base.get("metal", 0.0))
    if base.get("glass"):
        b.inputs["Transmission Weight"].default_value = float(base["glass"])
        b.inputs["IOR"].default_value = 1.33 if kind == "water" else 1.45
    if base.get("emit"):
        b.inputs["Emission Color"].default_value = (*_rgb(base["emit"]), 1)
        b.inputs["Emission Strength"].default_value = float(base.get("emit_strength", 4))
    if base.get("alpha") is not None and float(base["alpha"]) < 1:
        b.inputs["Alpha"].default_value = float(base["alpha"])
    tex = ASSETS.get("textures", {}).get(texture) if texture else None
    preset = kind if isinstance(kind, str) and kind in PRESETS else None
    if not tex and preset in SURFACES:
        auto = ASSETS.get("textures", {}).get(f"_auto_{preset}")
        if auto:
            _real_surface(nt, b, auto, color if color is not None else None)
            _mats[key] = m
            return m
    if not tex and preset and preset not in NO_DETAIL and not base.get("glass") and not base.get("emit"):
        _micro_detail(nt, b, float(base.get("rough", 0.5)))
    if tex:
        coord = nt.nodes.new("ShaderNodeTexCoord")
        mapn = nt.nodes.new("ShaderNodeMapping")
        mapn.inputs["Scale"].default_value = (tex.get("scale", 1),) * 3
        nt.links.new(coord.outputs["UV"], mapn.inputs["Vector"])

        def img(path, colour):
            n = nt.nodes.new("ShaderNodeTexImage")
            n.image = bpy.data.images.load(path, check_existing=True)
            if not colour:
                n.image.colorspace_settings.name = "Non-Color"
            nt.links.new(mapn.outputs["Vector"], n.inputs["Vector"])
            return n
        if tex.get("diffuse"):
            nt.links.new(img(tex["diffuse"], True).outputs["Color"], b.inputs["Base Color"])
        if tex.get("rough"):
            nt.links.new(img(tex["rough"], False).outputs["Color"], b.inputs["Roughness"])
        if tex.get("normal"):
            nm = nt.nodes.new("ShaderNodeNormalMap")
            nt.links.new(img(tex["normal"], False).outputs["Color"], nm.inputs["Color"])
            nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    _mats[key] = m
    return m


def _real_surface(nt, b, tex, tint=None):
    """A photo-scanned surface wrapped by box projection in real-world size (no UVs needed, no stretching on
    boxes, cylinders or the ground). tint recolours it (e.g. blue fabric) while keeping its detail."""
    coord = nt.nodes.new("ShaderNodeTexCoord")
    mapn = nt.nodes.new("ShaderNodeMapping")
    s = 1.0 / max(0.05, float(tex.get("size_m") or 2.0))
    mapn.inputs["Scale"].default_value = (s, s, s)
    nt.links.new(coord.outputs["Object"], mapn.inputs["Vector"])

    def img(path, colour):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(path, check_existing=True)
        n.projection, n.projection_blend = "BOX", 0.25
        if not colour:
            n.image.colorspace_settings.name = "Non-Color"
        nt.links.new(mapn.outputs["Vector"], n.inputs["Vector"])
        return n
    if tex.get("diffuse"):
        d = img(tex["diffuse"], True)
        out = d.outputs["Color"]
        if tint is not None:
            bw = nt.nodes.new("ShaderNodeRGBToBW")
            nt.links.new(out, bw.inputs["Color"])
            mul = nt.nodes.new("ShaderNodeMath")
            mul.operation, mul.use_clamp = "MULTIPLY", False
            mul.inputs[1].default_value = 2.0
            nt.links.new(bw.outputs["Val"], mul.inputs[0])
            mix = nt.nodes.new("ShaderNodeMix")
            mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
            mix.inputs["Factor"].default_value = 1.0
            mix.inputs["A"].default_value = (*_rgb(tint), 1)
            nt.links.new(mul.outputs[0], mix.inputs["B"])
            out = mix.outputs["Result"]
        nt.links.new(out, b.inputs["Base Color"])
    if tex.get("rough"):
        nt.links.new(img(tex["rough"], False).outputs["Color"], b.inputs["Roughness"])
    if tex.get("normal"):
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = 0.8
        nt.links.new(img(tex["normal"], False).outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])


def _micro_detail(nt, b, rough):
    """Real surfaces are never perfectly even: a little roughness variation and fine bumps stop a material
    looking like smooth plastic (cheap: two noise nodes)."""
    coord = nt.nodes.new("ShaderNodeTexCoord")
    n1 = nt.nodes.new("ShaderNodeTexNoise")
    n1.inputs["Scale"].default_value = 6.0
    n1.inputs["Detail"].default_value = 4.0
    nt.links.new(coord.outputs["Object"], n1.inputs["Vector"])
    rmap = nt.nodes.new("ShaderNodeMapRange")
    rmap.inputs["To Min"].default_value = max(0.02, rough - 0.12)
    rmap.inputs["To Max"].default_value = min(1.0, rough + 0.12)
    nt.links.new(n1.outputs["Fac"], rmap.inputs["Value"])
    nt.links.new(rmap.outputs["Result"], b.inputs["Roughness"])
    n2 = nt.nodes.new("ShaderNodeTexNoise")
    n2.inputs["Scale"].default_value = 140.0
    nt.links.new(coord.outputs["Object"], n2.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.06
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(n2.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])


def glow(obj, color="#7fd8ff", strength=6, pulse=0.0):
    """Makes an object shine (its own copy of the material). pulse = flashes per second (0 = steady)."""
    m = mat(color, emit=color, emit_strength=strength).copy()
    _assign(obj, m)
    if pulse:
        inp = m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"]
        step = max(1, round(FPS / (pulse * 4)))
        for f in range(1, frames(DURATION) + 1, step):
            inp.default_value = strength * (0.35 + 0.65 * (0.5 + 0.5 * math.sin((f / FPS) * pulse * 2 * math.pi)))
            inp.keyframe_insert("default_value", frame=f)
    return obj


def _as_mat(m):
    if m is None or isinstance(m, bpy.types.Material):
        return m
    if isinstance(m, str):
        return mat(m)
    return None


def _assign(obj, m):
    m = _as_mat(m)
    if obj is None or m is None:
        return
    objs = [obj] + [c for c in obj.children_recursive] if obj.type == "EMPTY" else [obj]
    for o in objs:
        if getattr(o, "data", None) is not None and hasattr(o.data, "materials"):
            o.data.materials.clear()
            o.data.materials.append(m)


# ── lighting & world ─────────────────────────────────────────────────────────
def sky(kind="day", strength=1.0, sun_angle=None, turn=0.0, hdri=True):
    """kind: day | sunset | sunrise | overcast | night | studio | space | indoor.
    Uses the real sky photo from Poly Haven when one was fetched for this scene (hdri=True)."""
    global _sky_kind
    _sky_kind = kind
    w = bpy.context.scene.world
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    nt.links.new(bg.outputs[0], out.inputs[0])
    elev = {"day": 40, "sunset": 4, "sunrise": 6, "overcast": 50, "night": -10, "studio": 50, "space": 25,
            "indoor": 60}.get(kind, 40) if sun_angle is None else sun_angle
    hdr = ASSETS.get("hdri") if hdri and kind not in ("space", "studio") else None
    if hdr:
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(hdr, check_existing=True)
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Rotation"].default_value = (0, 0, math.radians(turn))
        tc = nt.nodes.new("ShaderNodeTexCoord")
        nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
        bg.inputs["Strength"].default_value = 1.0 * strength
        if kind in ("day", "sunset", "sunrise"):
            _sun(elev, turn + 30, 2.0 if kind == "day" else 1.2, "#fff1dc" if kind == "day" else "#ffb36b")
    elif kind in ("day", "sunset", "sunrise", "overcast"):
        s = nt.nodes.new("ShaderNodeTexSky")
        try:
            s.sky_type = "MULTIPLE_SCATTERING"
        except TypeError:
            pass
        s.sun_disc = False
        s.sun_elevation = math.radians(max(1, elev))
        s.sun_rotation = math.radians(turn + 30)
        nt.links.new(s.outputs[0], bg.inputs["Color"])
        bg.inputs["Strength"].default_value = {"day": 0.3, "overcast": 0.45}.get(kind, 0.5) * strength
        if kind != "overcast":
            _sun(elev, turn + 30, 4.0 if kind == "day" else 4.5, "#fff1dc" if kind == "day" else "#ffb070")
    elif kind == "night":
        bg.inputs["Color"].default_value = (*_rgb("#0b1530"), 1)
        bg.inputs["Strength"].default_value = 0.6 * strength
        _sun(35, turn + 200, 0.25, "#9fb6ff")
    elif kind == "space":
        grad = nt.nodes.new("ShaderNodeTexGradient")
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*_rgb("#0b1236"), 1)
        ramp.color_ramp.elements[1].color = (*_rgb("#3a2a8a"), 1)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        sep = nt.nodes.new("ShaderNodeMapping")
        sep.inputs["Rotation"].default_value = (0, math.radians(-90), math.radians(turn))
        nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
        nt.links.new(sep.outputs["Vector"], grad.inputs["Vector"])
        nt.links.new(grad.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
        bg.inputs["Strength"].default_value = 1.6
        _sun(20, turn + 40, 5.0, "#fff6e8")
        rim = _sun(10, turn + 220, 2.5, "#7aa2ff")      # cool rim light so objects stand out from space
        stars(500)
    else:   # studio / indoor: soft neutral backdrop with key, fill and rim lights
        bg.inputs["Color"].default_value = (*_rgb("#7d8590" if kind == "studio" else "#efe6da"), 1)
        bg.inputs["Strength"].default_value = 0.35 * strength
        studio = ASSETS.get("hdri_studio")
        if studio:   # the camera sees the plain backdrop; light and reflections come from a real studio photo
            env = nt.nodes.new("ShaderNodeTexEnvironment")
            env.image = bpy.data.images.load(studio, check_existing=True)
            bg2 = nt.nodes.new("ShaderNodeBackground")
            bg2.inputs["Strength"].default_value = 0.6 * strength
            nt.links.new(env.outputs["Color"], bg2.inputs["Color"])
            lp = nt.nodes.new("ShaderNodeLightPath")
            mix = nt.nodes.new("ShaderNodeMixShader")
            nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
            nt.links.new(bg2.outputs[0], mix.inputs[1])
            nt.links.new(bg.outputs[0], mix.inputs[2])
            nt.links.new(mix.outputs[0], out.inputs[0])
        area((4, -5, 6), 900, "#fff4e6", 4)
        area((-6, -3, 3), 300, "#e6f0ff", 4)
        area((0, 6, 5), 500, "#ffffff", 3)


def _sun(elev_deg, azim_deg, energy, color):
    d = bpy.data.lights.new("Sun", "SUN")
    d.energy, d.color, d.angle = energy, _rgb(color), math.radians(1.5)
    o = bpy.data.objects.new("Sun", d)
    bpy.context.scene.collection.objects.link(o)
    o.rotation_euler = Euler((math.radians(90 - elev_deg), 0, math.radians(azim_deg)))
    return o


def area(loc, power=500, color="#ffffff", size=3):
    d = bpy.data.lights.new("Area", "AREA")
    d.energy, d.color, d.size = power, _rgb(color), size
    o = bpy.data.objects.new("Area", d)
    bpy.context.scene.collection.objects.link(o)
    o.location = loc
    _look_at(o, (0, 0, 0.5))
    return o


def point_light(loc, power=200, color="#ffffff", radius=0.2):
    d = bpy.data.lights.new("Point", "POINT")
    d.energy, d.color, d.shadow_soft_size = power, _rgb(color), radius
    o = bpy.data.objects.new("Point", d)
    bpy.context.scene.collection.objects.link(o)
    o.location = loc
    return o


def three_point(subject=None, strength=1.0, camera_angle=None):
    """Cinematic 3-point lighting around the hero object(s): a warm key light 45 degrees to the side of the
    camera, a big soft cool fill on the other side, and a rim spot light from behind that outlines the edges
    so the subject separates from the background. Use it for a hero object (studio/indoor/night scenes or
    close-ups), not instead of the sun outdoors."""
    if ASSETS.get("auto_light") is not False:      # the automatic film lighting already does this
        return []
    objs = _as_list(subject) or [o for o in bpy.context.scene.objects if o.type in ("MESH", "CURVE", "FONT")
                                 and not o.get("kit_bg") and o.dimensions.length < 150]
    bpy.context.view_layer.update()
    lo, hi = _bounds(objs)
    centre, r = (lo + hi) / 2, max(0.4, (hi - lo).length / 2)
    cam_az = _cam_info.get("angle", -60.0) if camera_angle is None else float(camera_angle)
    dist = max(3.0, 3.0 * r)
    k = (dist / 3.0) ** 2 * float(strength)          # same brightness on the subject whatever its size

    def place(az, elev, d):
        a, e = math.radians(az), math.radians(elev)
        return centre + Vector((math.cos(a) * math.cos(e), math.sin(a) * math.cos(e), math.sin(e))) * d

    key_l = area(tuple(place(cam_az + 45, 45, dist)), 750 * k, "#ffe9d8", max(1.0, r))          # ~5500K
    _look_at(key_l, centre)
    fill = area(tuple(place(cam_az - 60, 20, dist * 1.3)), 250 * k * 1.69, "#e4edff", max(2.0, 2 * r))  # ~6500K
    _look_at(fill, centre)
    d = bpy.data.lights.new("Rim", "SPOT")
    d.energy, d.color, d.spot_size, d.spot_blend = 1000 * k, _rgb("#ffffff"), math.radians(40), 0.35
    d.shadow_soft_size = 0.3
    rim = bpy.data.objects.new("Rim", d)
    bpy.context.scene.collection.objects.link(rim)
    rim.location = place(cam_az + 180, 40, dist)
    _look_at(rim, centre + Vector((0, 0, r * 0.3)))
    return key_l, fill, rim


def _as_list(x):
    if x is None:
        return []
    if isinstance(x, (list, tuple)):
        out = []
        for i in x:
            out += _as_list(i)
        return out
    return [x] if hasattr(x, "type") else []


def stars(n=400, radius=80):
    m = mat("#ffffff", emit="#ffffff", emit_strength=30)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=0.1)
    proto = bpy.context.object
    proto["kit_bg"] = True
    _assign(proto, m)
    for _ in range(n):
        o = proto.copy()
        o["kit_bg"] = True
        bpy.context.scene.collection.objects.link(o)
        v = Vector((_rng.uniform(-1, 1), _rng.uniform(-1, 1), _rng.uniform(-0.2, 1))).normalized() * radius
        o.location = v
        o.scale = (_rng.uniform(0.5, 2),) * 3
    proto.hide_render = True


def ground(kind="sand", size=400, color=None, texture=None, z=0.0):
    """kind: sand | grass | concrete | asphalt | snow | water | rock | floor | studio | none."""
    if kind in (None, "none"):
        return None
    if kind == "studio":   # seamless curved backdrop
        bpy.ops.mesh.primitive_plane_add(size=1)
        o = bpy.context.object
        o.scale = (40, 30, 1)
        o.location = (0, 0, z)
        bev = o.modifiers.new("curve", "SIMPLE_DEFORM")
        _assign(o, mat("#6e7782", rough=0.75))       # mid-tone slate, so white captions and light objects pop
        bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 15, 10 + z), rotation=(math.radians(90), 0, 0))
        wall = bpy.context.object
        wall.scale = (40, 20, 1)
        _assign(wall, mat("#59616b", rough=0.8))
        o.modifiers.remove(bev)
        return o
    bpy.ops.mesh.primitive_plane_add(size=size, location=(0, 0, z))
    o = bpy.context.object
    preset = {"floor": "concrete"}.get(kind, kind)
    if kind == "water":
        m = mat("water", color=color or "#2f7fa8")
        nt = m.node_tree
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 6
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.25
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], nt.nodes["Principled BSDF"].inputs["Normal"])
        _assign(o, m)
    else:
        _assign(o, mat(preset, color=color, texture=texture))
    return o


# ── shapes ───────────────────────────────────────────────────────────────────
def _vec3(v, default=(0, 0, 0)):
    if v is None or isinstance(v, (bpy.types.Material, str)):
        return tuple(default)
    if isinstance(v, (int, float)):
        return (0, 0, float(v))           # a single number = turn around Z
    v = list(v)[:3]
    return tuple(float(x) for x in v + [0] * (3 - len(v)))


def _place(o, loc, rot, m, smooth=True):
    # be forgiving: a material passed in the loc/rot slot is used as the material
    for v in (loc, rot):
        if isinstance(v, bpy.types.Material) and m is None:
            m = v
    o.location = _vec3(loc)
    o.rotation_euler = Euler([math.radians(a) for a in _vec3(rot)])
    if m is not None:
        _assign(o, m)
    if smooth and o.type == "MESH":
        for p in o.data.polygons:
            p.use_smooth = True
    return o


def box(size=(1, 1, 1), loc=(0, 0, 0), rot=(0, 0, 0), m=None, bevel=0.02):
    """A box. size = (x, y, z) in metres; loc = centre."""
    if isinstance(size, (int, float)):
        size = (size, size, size)
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.object
    o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    if bevel:
        mod = o.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments, mod.limit_method = min(bevel, min(size) * 0.45), 3, "ANGLE"
    return _place(o, loc, rot, m, smooth=bool(bevel))


def cyl(r=0.5, h=1.0, loc=(0, 0, 0), rot=(0, 0, 0), m=None, r_top=None, hollow=0.0, verts=64, arc=360,
        hole=None):
    """Cylinder standing on Z (loc = centre). r_top makes a cone/frustum. hollow = wall thickness (makes a
    tube/ring). hole = (inner radius at bottom, inner radius at top) cuts a custom hole, e.g. a sloped
    stadium stand or a bowl: cyl(r=9, h=1.6, hole=(6, 8)). arc < 360 cuts a slice away (cutaway view)."""
    rt = r if r_top is None else r_top
    if rt == r:
        bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=h, vertices=verts)
    else:
        bpy.ops.mesh.primitive_cone_add(radius1=r, radius2=rt, depth=h, vertices=verts)
    o = bpy.context.object
    if hole:
        _hole(o, hole[0], hole[1], h, verts)
    elif hollow:
        _hollow(o, r, rt, h, hollow, verts)
    if arc < 360:
        _cut_slice(o, max(r, rt) * 1.5, h * 1.5, arc)
    o2 = _place(o, loc, rot, m)
    _auto_smooth(o2)
    return o2


def _hollow(o, r, rt, h, wall, verts):
    bpy.ops.mesh.primitive_cone_add(radius1=max(0.01, r - wall), radius2=max(0.01, rt - wall), depth=h * 1.2,
                                    vertices=verts, location=o.location)
    inner = bpy.context.object
    mod = o.modifiers.new("hollow", "BOOLEAN")
    mod.object, mod.operation = inner, "DIFFERENCE"
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(inner, do_unlink=True)


def _hole(o, rb, rtop, h, verts):
    """Cuts a hole whose radius goes from rb (bottom) to rtop (top), extended past both caps."""
    ext = h * 0.1
    k = (rtop - rb) / h
    bpy.ops.mesh.primitive_cone_add(radius1=max(0.01, rb - k * ext), radius2=max(0.01, rtop + k * ext),
                                    depth=h + 2 * ext, vertices=verts, location=o.location)
    inner = bpy.context.object
    mod = o.modifiers.new("hole", "BOOLEAN")
    mod.object, mod.operation = inner, "DIFFERENCE"
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(inner, do_unlink=True)


def _cut_slice(o, R, h, arc):
    """Removes a pie slice of (360 - arc) degrees, facing -Y (towards the default camera side)."""
    gap = math.radians(360 - arc)
    pts = [(0, 0)]
    for i in range(17):
        a = -math.pi / 2 - gap / 2 + gap * i / 16
        pts.append((math.cos(a) * R * 1.2, math.sin(a) * R * 1.2))
    mesh = bpy.data.meshes.new("cut")
    vs = [(x, y, -h) for x, y in pts] + [(x, y, h) for x, y in pts]
    n = len(pts)
    faces = [list(range(n))[::-1], list(range(n, 2 * n))] + [[i, (i + 1) % n, (i + 1) % n + n, i + n] for i in range(n)]
    mesh.from_pydata(vs, [], faces)
    cutter = bpy.data.objects.new("cut", mesh)
    bpy.context.scene.collection.objects.link(cutter)
    cutter.location = o.location
    mod = o.modifiers.new("cut", "BOOLEAN")
    mod.object, mod.operation = cutter, "DIFFERENCE"
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cutter, do_unlink=True)


def _auto_smooth(o):
    try:
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.shade_auto_smooth(angle=math.radians(40))
    except Exception:
        pass


def sphere(r=0.5, loc=(0, 0, 0), m=None, scale=(1, 1, 1), half=False):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, segments=48, ring_count=24)
    o = bpy.context.object
    o.scale = scale
    if half:
        _cut_box(o, (0, 0, -r), (r * 3, r * 3, r * 2))
    return _place(o, loc, (0, 0, 0), m)


def _cut_box(o, centre, size):
    bpy.ops.mesh.primitive_cube_add(size=1, location=Vector(o.location) + Vector(centre))
    c = bpy.context.object
    c.scale = size
    mod = o.modifiers.new("cut", "BOOLEAN")
    mod.object, mod.operation = c, "DIFFERENCE"
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(c, do_unlink=True)


def cone(r=0.5, h=1.0, loc=(0, 0, 0), rot=(0, 0, 0), m=None):
    return cyl(r=r, h=h, loc=loc, rot=rot, m=m, r_top=0.0001)


def torus(R=1.0, r=0.15, loc=(0, 0, 0), rot=(0, 0, 0), m=None, scale=(1, 1, 1)):
    bpy.ops.mesh.primitive_torus_add(major_radius=R, minor_radius=r, major_segments=96, minor_segments=16)
    o = bpy.context.object
    o.scale = scale
    return _place(o, loc, rot, m)


def plane(size=(1, 1), loc=(0, 0, 0), rot=(0, 0, 0), m=None):
    if isinstance(size, (int, float)):
        size = (size, size)
    bpy.ops.mesh.primitive_plane_add(size=1)
    o = bpy.context.object
    o.scale = (size[0], size[1], 1)
    return _place(o, loc, rot, m, smooth=False)


def tube(points, radius=0.05, m=None, closed=False):
    """A pipe/cable/wire through a list of (x, y, z) points."""
    cu = bpy.data.curves.new("tube", "CURVE")
    cu.dimensions, cu.bevel_depth, cu.bevel_resolution = "3D", radius, 4
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(len(points) - 1)
    for bp, p in zip(sp.bezier_points, points):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = "AUTO"
    sp.use_cyclic_u = closed
    o = bpy.data.objects.new("tube", cu)
    bpy.context.scene.collection.objects.link(o)
    m = _as_mat(m) or (radius if isinstance(radius, bpy.types.Material) else None)
    if m is not None:
        cu.materials.append(m)
    return o


def text(body, size=0.6, loc=(0, 0, 0), rot=(90, 0, 0), m=None, depth=0.05, face_camera=True):
    """3D text (centred). With face_camera it always turns to the camera."""
    cu = bpy.data.curves.new("txt", "FONT")
    cu.body, cu.size, cu.extrude, cu.align_x, cu.align_y = str(body)[:40], size, depth, "CENTER", "CENTER"
    o = bpy.data.objects.new("txt", cu)
    bpy.context.scene.collection.objects.link(o)
    o.location, o.rotation_euler = _vec3(loc), Euler([math.radians(a) for a in _vec3(rot, (90, 0, 0))])
    cu.materials.append(_as_mat(m) or mat("#ffffff", emit="#ffffff", emit_strength=2))
    if face_camera:
        _labels.append(o)
    return o


def arrow(start, end, color="#ffd60a", thickness=0.08, m=None):
    """A solid 3D arrow from start to end."""
    a, b = Vector(start), Vector(end)
    d = b - a
    L = d.length
    if L < 1e-4:
        return None
    if isinstance(color, bpy.types.Material):
        m, color = color, "#ffd60a"
    m = _as_mat(m) or mat(color, emit=color, emit_strength=1.5)
    head = min(L * 0.35, thickness * 6)
    shaft = cyl(r=thickness, h=L - head, m=m, verts=24)
    tip = cyl(r=thickness * 2.6, h=head, m=m, r_top=0.0001, verts=24)
    shaft.location = (0, 0, (L - head) / 2)
    tip.location = (0, 0, L - head / 2)
    g = group("arrow", shaft, tip)
    g.location = a
    g.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
    return g


def group(name="group", *objs):
    """Parents objects to one handle you can move/rotate/scale/animate together."""
    e = bpy.data.objects.new(str(name), None)
    bpy.context.scene.collection.objects.link(e)

    def flat(items):
        for o in items:
            if isinstance(o, (list, tuple, set)):
                yield from flat(o)
            elif isinstance(o, bpy.types.Object):
                yield o
    for o in flat(objs):
        o.parent = e
    return e


def copy(o, loc=None, rot=None, scale=None):
    _budget["copies"] += 1
    if _budget["copies"] > MAX_COPIES:      # render-time guard: too many copies make scenes crawl
        return o
    c = o.copy()
    if o.data is not None:
        c.data = o.data   # linked: cheap
    ad = c.animation_data
    if ad and ad.action:  # its own copy of the animation (a shared one made every copy move as one)
        slot_name = getattr(getattr(ad, "action_slot", None), "name_display", None)
        act = ad.action.copy()
        ad.action = act
        slots = getattr(act, "slots", None)
        if slots and len(slots):
            try:
                ad.action_slot = next((sl for sl in slots if sl.name_display == slot_name), slots[0])
            except (AttributeError, TypeError, RuntimeError):
                pass
    bpy.context.scene.collection.objects.link(c)
    if loc is not None:
        c.location = loc
    if rot is not None:
        c.rotation_euler = Euler([math.radians(a) for a in rot])
    if scale is not None:
        c.scale = scale
    return c


def ring_of(o, count=24, radius=3.0, z=None, squash=1.0, face_center=True, start=0.0, arc=360.0):
    """Repeats an object around a circle/oval (seats in a stadium, bolts on a wheel, fan blades)."""
    out = []
    n = max(1, min(400, int(count)))
    for i in range(n):
        a = math.radians(start + (arc * i / n if arc >= 360 else arc * i / max(1, n - 1)))
        loc = (math.cos(a) * radius, math.sin(a) * radius * squash, o.location.z if z is None else z)
        c = o if i == 0 else copy(o)
        c.location = loc
        if face_center:
            c.rotation_euler.z = a + math.pi / 2
        out.append(c)
    return out


def row_of(o, count=10, step=(0.5, 0, 0)):
    """Repeats an object in a straight line."""
    out = []
    base = Vector(o.location)
    for i in range(max(1, min(400, int(count)))):
        c = o if i == 0 else copy(o)
        c.location = base + Vector(step) * i
        out.append(c)
    return out


def model(name, loc=(0, 0, 0), rot=(0, 0, 0), size=1.0):
    """Imports a ready-made 3D model by key: a real downloaded model (Sketchfab, CC0/Standard), one built
    with Sculta, or a Poly Haven model you requested in assets.models. It is scaled so its largest side is
    `size` metres, set standing on the ground at loc, and returned as ONE handle to move / spin / drop.
    Returns None if that model isn't available (then build the object yourself)."""
    path = ASSETS.get("models", {}).get(name)
    if not path:
        return None
    if str(path).lower().endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp")):
        return planet(name, radius=max(0.1, float(size) / 2), loc=loc)   # a real map → a real globe
    before = set(bpy.data.objects)
    try:
        if path.endswith(".blend"):
            with bpy.data.libraries.load(path) as (src, dst):
                dst.objects = src.objects
            for o in dst.objects:
                if o is not None:
                    bpy.context.scene.collection.objects.link(o)
        else:
            bpy.ops.import_scene.gltf(filepath=path)
    except Exception:
        return None
    for o in [o for o in bpy.data.objects if o not in before and o.type in ("CAMERA", "LIGHT")]:
        bpy.data.objects.remove(o, do_unlink=True)        # downloaded files sometimes bring their own
    new = [o for o in bpy.data.objects if o not in before and o.parent is None]
    if not new:
        return None
    _simplify([o for o in bpy.data.objects if o not in before and o.type == "MESH"],
              int(ASSETS.get("model_faces", 150000)))
    g = group(name, *new)
    bpy.context.view_layer.update()
    meshes = _drop_backdrops([o for o in bpy.data.objects if o not in before and o.type == "MESH"])
    lo, hi = _shape_bounds(meshes)
    big = max(hi - lo) or 1
    for o in new:
        o.location -= Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    g.scale = (size / big,) * 3
    g.location = loc
    g.rotation_euler = Euler([math.radians(a) for a in rot])
    _actors.append(g)
    return g


def _mesh_box(o, dg):
    """World-space box of a mesh AS IT LOOKS (skinned/posed models included), from a sample of its vertices."""
    try:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
    except RuntimeError:
        return None
    vs = me.vertices
    if not len(vs):
        ev.to_mesh_clear()
        return None
    step = max(1, len(vs) // 4000)
    mw = o.matrix_world
    pts = [mw @ vs[i].co for i in range(0, len(vs), step)]
    ev.to_mesh_clear()
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _shape_bounds(meshes):
    """Bounds of what you actually see (deformed by its skeleton if it has one); falls back to bound boxes."""
    dg = bpy.context.evaluated_depsgraph_get()
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in meshes:
        b = _mesh_box(o, dg)
        if b is None:
            continue
        lo, hi = Vector(map(min, lo, b[0])), Vector(map(max, hi, b[1]))
    if lo.x > hi.x:
        return _bounds(meshes)
    return lo, hi


def _drop_backdrops(meshes):
    """Downloaded models sometimes come with their own floor or backdrop plane, far bigger than the object;
    it made the real object come out tiny. Such flat, oversized meshes are hidden and ignored."""
    if len(meshes) < 2:
        return meshes
    dg = bpy.context.evaluated_depsgraph_get()
    boxes = {o: _mesh_box(o, dg) for o in meshes}
    keep = []
    for o in meshes:
        b = boxes[o]
        if b is None:
            continue
        d = b[1] - b[0]
        others = [boxes[x] for x in meshes if x is not o and boxes[x] is not None]
        if others:
            olo = Vector(map(min, *[x[0] for x in others])) if len(others) > 1 else others[0][0]
            ohi = Vector(map(max, *[x[1] for x in others])) if len(others) > 1 else others[0][1]
            rest = max(ohi - olo) or 1e-6
            if min(d) < 0.03 * max(d) and max(d) > 3 * rest:
                o.hide_render = True
                o.hide_viewport = True
                continue
        keep.append(o)
    return keep or meshes


def _simplify(meshes, target):
    """Very detailed downloaded models are simplified to about `target` faces: on a phone screen they look the
    same, and they render much faster. Small parts keep their detail (only meshes above the average shrink)."""
    total = sum(len(o.data.polygons) for o in meshes)
    if total <= target or not meshes:
        return total
    ratio = max(0.05, target / total)
    seen = set()
    for o in meshes:
        n = len(o.data.polygons)
        if n < 500 or o.data.name in seen:                  # tiny parts (bolts, logos) stay as they are
            continue
        seen.add(o.data.name)
        mod = o.modifiers.new("simplify", "DECIMATE")
        mod.ratio = ratio
        mod.use_collapse_triangulate = True
    return total


def part(handle, name):
    """The movable parts of a model whose name contains `name` (e.g. part(van, "wheel") → its 4 wheels),
    so you can spin wheels, open a lid or turn blades. Returns a list (empty if none)."""
    if handle is None:
        return []
    out, stack = [], list(handle.children)
    while stack:
        o = stack.pop()
        stack += list(o.children)
        if str(name).lower() in o.name.lower():
            if not any(p in out for p in _ancestors(o)):     # the top-most match only (not its sub-meshes)
                out.append(o)
    for o in out:
        o.rotation_mode = "XYZ"
    return out


def _ancestors(o):
    p = o.parent
    while p is not None:
        yield p
        p = p.parent


# ── motion ───────────────────────────────────────────────────────────────────
def key(o, t, loc=None, rot=None, scale=None, ease=True):
    """Keyframe at time t (s). rot in degrees."""
    f = frames(t)
    if loc is not None:
        o.location = loc
        o.keyframe_insert("location", frame=f)
    if rot is not None:
        o.rotation_euler = Euler([math.radians(a) for a in rot])
        o.keyframe_insert("rotation_euler", frame=f)
    if scale is not None:
        o.scale = scale if isinstance(scale, (list, tuple)) else (scale,) * 3
        o.keyframe_insert("scale", frame=f)
    if not ease:
        _linear(o)


def _linear(o):
    ad = o.animation_data
    if not ad or not ad.action:
        return
    fcurves = getattr(ad.action, "fcurves", None)
    if fcurves is None:   # Blender 5 layered actions
        fcurves = [fc for layer in ad.action.layers for strip in layer.strips
                   for bag in strip.channelbags for fc in bag.fcurves]
    for fc in fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"


def pop_in(o, t=0.0, dur=0.5):
    """Grows from nothing with a little bounce."""
    s = Vector(o.scale)
    key(o, t, scale=(0.001,) * 3)
    key(o, t + dur * 0.7, scale=tuple(s * 1.08))
    key(o, t + dur, scale=tuple(s))


def move(o, to, t0=0.0, t1=1.0, frm=None):
    key(o, t0, loc=tuple(frm) if frm else tuple(o.location))
    key(o, t1, loc=tuple(to))


def spin(o, rate=90.0, axis="z", t0=0.0, t1=None):
    """Turns steadily (degrees per second)."""
    t1 = DURATION if t1 is None else t1
    i = "xyz".index(axis)
    r0 = [math.degrees(a) for a in o.rotation_euler]
    r1 = list(r0)
    r1[i] += rate * (t1 - t0)
    key(o, t0, rot=r0, ease=False)
    key(o, t1, rot=r1, ease=False)


def bob(o, height=0.15, period=2.0):
    base = Vector(o.location)
    t = 0.0
    while t <= DURATION + 0.01:
        key(o, t, loc=tuple(base + Vector((0, 0, height * math.sin(t / period * 2 * math.pi)))))
        t += period / 4


def physics(o, active=True, mass=1.0, shape="BOX", bounce=0.1, friction=0.6):
    """Real rigid-body physics: active objects fall/tip/collide; passive ones (floor, table) stay put."""
    global _physics
    sc = bpy.context.scene
    if sc.rigidbody_world is None:
        bpy.ops.rigidbody.world_add()
        sc.rigidbody_world.point_cache.frame_start = 1
        sc.rigidbody_world.point_cache.frame_end = frames(DURATION) + 1
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.rigidbody.object_add(type="ACTIVE" if active else "PASSIVE")
    rb = o.rigid_body
    rb.mass, rb.collision_shape, rb.restitution, rb.friction = mass, shape, bounce, friction
    _physics = True
    return o


def flow(start, end, color="#7fd8ff", count=24, speed=0.6, curve=0.5, size=0.1, spread=0.15, t0=0.0):
    """Glowing particles streaming along a curve: air, water, heat, electricity, signals, blood…"""
    a, b = Vector(start), Vector(end)
    mid = (a + b) / 2 + Vector((0, 0, curve))
    m = mat(color, emit=color, emit_strength=14)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=size, segments=12, ring_count=8)
    proto = bpy.context.object
    _assign(proto, m)
    n = max(3, min(80, int(count), MAX_PARTICLES - _budget["particles"]))
    if n <= 3 and _budget["particles"] >= MAX_PARTICLES:
        n = 3
    _budget["particles"] += n
    nf = frames(DURATION)
    step = 1
    for i in range(n):
        o = proto if i == 0 else copy(proto)
        off = i / n
        jit = Vector((_rng.uniform(-1, 1), _rng.uniform(-1, 1), _rng.uniform(-1, 1))) * spread
        for f in range(1, nf + 1, step):
            t = (f - 1) / FPS
            if t < t0:
                o.location = a + jit
                o.scale = (0.001,) * 3
            else:
                k = (off + (t - t0) * speed) % 1.0
                p = (1 - k) ** 2 * a + 2 * (1 - k) * k * mid + k ** 2 * b
                o.location = p + jit
                s = 0.25 + 0.75 * math.sin(k * math.pi)
                o.scale = (s, s, s)
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("scale", frame=f)
    return proto


# ── real photos (free to show: public domain / CC0, fetched for this video) ──
def photo(key):
    """Path of a free-to-show real photo fetched for this video, or None."""
    return ASSETS.get("photos", {}).get(key)


def photo_material(key, rough=0.6, emit=0.0, fallback="#888888"):
    """A material that wraps a real photo onto a model (e.g. an Earth map on a sphere, a facade on a box).
    Falls back to a plain colour if the photo isn't available."""
    path = photo(key)
    if not path:
        return mat(fallback, rough=rough)
    k = ("photo", key, rough, emit)
    if k in _mats:
        return _mats[k]
    m = bpy.data.materials.new(f"photo_{key}")
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(path, check_existing=True)
    nt.links.new(tex.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = rough
    if emit:
        nt.links.new(tex.outputs["Color"], b.inputs["Emission Color"])
        b.inputs["Emission Strength"].default_value = emit
    _mats[k] = m
    return m


def backdrop(key, distance=40.0, height=None, brightness=1.0):
    """Puts a real photo (a skyline, a landscape) on a big card far behind the scene, always facing the camera."""
    path = photo(key)
    if not path:
        return None
    img = bpy.data.images.load(path, check_existing=True)
    w, h = img.size if img.size[0] else (16, 9)
    H = height or distance * 0.9
    o = plane((H * w / max(1, h), H), loc=(0, distance, H * 0.35), rot=(90, 0, 0),
              m=photo_material(key, rough=1.0, emit=0.9 * brightness))
    o["kit_bg"] = True
    _labels.append(o)            # turns to face the camera like labels do
    return o


def fog(height=1.2, size=60.0, density=0.5, color="#dfe7ef", layers=6):
    """Cheap fog/mist hugging the ground (stacked soft transparent sheets). Real Blender volumes are far too
    slow to render here, so always use this instead."""
    out = []
    if ASSETS.get("lite"):                       # heavy scene: 2 sheets of mist instead of many
        density, layers = density * 0.7, 2
    for i in range(max(2, min(int(layers), 10))):
        z = height * (i + 0.5) / layers
        o = plane((size, size), loc=(0, 0, z), m=mat(color, rough=1.0, alpha=max(0.02, density / layers * 1.4)))
        o["kit_bg"] = True
        out.append(o)
    return out


# ── storytelling ─────────────────────────────────────────────────────────────
def _tone(skin):
    """Old code passed a hex skin colour: map it to light / medium / dark."""
    if isinstance(skin, str) and skin.startswith("#") and len(skin) == 7:
        lum = sum(int(skin[i:i + 2], 16) for i in (1, 3, 5)) / 3
        return "light" if lum > 170 else ("medium" if lum > 115 else "dark")
    return skin or "light"


def person(loc=(0, 0, 0), pose="stand", gender="female", age=30, skin="light", build="average", outfit="casual",
           rot=0.0, scale=1.0, look_up=0.0, look_at=None, point_at=None, t0=0.0, color=None, pants=None):
    """A REAL-LOOKING dressed person (MakeHuman, CC0) standing on the ground at loc, facing -Y (the front camera).
    pose: stand | idle | talk | point | wave | cheer | think | shrug | hold (both hands forward, e.g. a box) |
    hold_one (right hand) | walk (legs swing; move it with move()/follow()) | sit | type | crouch | look_up.
    pose can also be a timeline: [(0, "stand"), (1.6, "point")] → changes pose on those seconds (on the beat).
    gender male|female, age in years (or child|teen|adult|old), skin light|medium|dark, build slim|average|
    athletic|heavy, outfit casual|work|suit|sport. look_up = degrees, look_at = a point (x,y,z) to face/look at,
    point_at = a point the right arm points to. rot = turn in degrees. Returns ONE handle to move/rotate.
    hand(p, "R") gives the palm, to hold things (parent an object to it) or aim a close_up at."""
    handle = bpy.data.objects.new("person", None)
    bpy.context.scene.collection.objects.link(handle)
    handle.location = _vec3(loc)
    handle.rotation_euler.z = math.radians(float(rot) if isinstance(rot, (int, float)) else _vec3(rot)[2])
    handle.scale = (float(scale),) * 3
    try:
        import people
        if not people.available():
            return handle
        rig, meshes = people.make(gender=gender, age=age, build=build, skin=_tone(skin), outfit=outfit,
                                  seed=_rng.randint(0, 999))
    except Exception as e:                       # no people kit → an empty handle (nothing drawn), never a fake
        print(f"PEOPLE: not drawn ({type(e).__name__}: {str(e)[:120]})", file=sys.stderr)
        return handle
    rig.parent = handle
    bpy.context.view_layer.update()
    handle["rig"] = rig.name

    def local_dir(pt, bone):
        bpy.context.view_layer.update()
        b = rig.pose.bones.get(bone)
        p = rig.matrix_world.inverted() @ Vector(_vec3(pt))
        return tuple(p - (b.head if b else Vector((0, 0, 1.4))))

    def look_angles():
        if look_at is None:
            return float(look_up or 0), 0.0
        d = Vector(local_dir(look_at, "head"))
        turn = math.degrees(math.atan2(d.x, -d.y)) if d.length else 0
        up = math.degrees(math.atan2(d.z, math.hypot(d.x, d.y))) if d.length else 0
        return up, max(-70, min(70, turn))
    timeline = pose if isinstance(pose, (list, tuple)) else [(float(t0), pose)]
    timeline = sorted((float(t), str(p)) for t, p in timeline)
    cyclic = {"walk", "wave", "talk", "type"}
    end = frames(DURATION)

    def set_pose(name, phase):
        up, turn = look_angles()
        if name == "look_up" and not up:
            up = 40
        pt = None
        if point_at is not None and name == "point":
            pt = Vector(local_dir(point_at, "upperarm01.R"))
            if pt.x > 0.15:
                pt = Vector(local_dir(point_at, "upperarm01.L"))
            pt = tuple(pt)
        people.pose(rig, name, phase=phase, look_up=up, look_turn=turn, point=pt)
    for k, (t, name) in enumerate(timeline):
        t_next = timeline[k + 1][0] if k + 1 < len(timeline) else DURATION + 1
        f0 = max(1, frames(max(0.0, t)) if k else 1)
        if k:                                     # hold the previous pose until just before the change
            set_pose(timeline[k - 1][1], 0.0)
            people.key_all(rig, max(1, f0 - max(2, round(FPS * 0.3))))
        if name in cyclic:
            step = max(1, round(FPS * 0.12))
            f = f0
            while f <= min(end, frames(min(DURATION, t_next))):
                set_pose(name, ((f - f0) / FPS) / (0.9 if name == "walk" else 0.5))
                people.key_all(rig, f)
                f += step
        else:
            set_pose(name, 0.0)
            people.key_all(rig, f0)
    sc = bpy.context.scene
    sc.frame_set(1)
    bpy.context.view_layer.update()
    vis = [o for o in meshes if not o.hide_render]
    lo, _hi = _shape_bounds(vis)                  # feet on the ground (sitting → the seat is the shins' height)
    rig.location.z -= (lo.z - handle.location.z) / max(1e-6, handle.scale.z)
    _actors.append(handle)
    return handle


def hand(p, side="R"):
    """The palm of a person from person(): parent a held object to it (obj.parent = hand(p)) or aim a camera at it.
    Returns None if the person isn't drawn."""
    try:
        import people
        rig = bpy.data.objects.get(p["rig"]) if p is not None and "rig" in p else None
        return people.hand_anchor(rig, side) if rig else None
    except Exception:
        return None


def screen(text_="", loc=(0, 0, 1.2), size=(1.6, 0.9), rot=0.0, color="#4cc9f0", text_color="#ffffff",
           text_size=None, image=None):
    """A monitor / display / phone screen facing -Y, glowing, with optional text on it."""
    w, h = size
    frame = box((w + 0.08, 0.06, h + 0.08), loc=(0, 0, 0), m=mat("black", rough=0.3))
    panel_m = photo_material(image, rough=0.3, emit=1.6) if image and photo(image) else mat(color, emit=color, emit_strength=2.5)
    panel = plane((w, h), loc=(0, -0.035, 0), rot=(90, 0, 0), m=panel_m)
    parts = [frame, panel]
    if text_:
        tx = text(text_, size=text_size or h * 0.22, loc=(0, -0.045, 0), rot=(90, 0, 0), face_camera=False,
                  m=mat(text_color, emit=text_color, emit_strength=4))
        parts.append(tx)
    g = group("screen", *parts)
    g.location = _vec3(loc)
    g.rotation_euler.z = math.radians(float(rot) if isinstance(rot, (int, float)) else _vec3(rot)[2])
    return g


def signal(start, end, t0=0.0, dur=1.5, color="#ffd60a", size=0.2, arc=0.0, trail=6):
    """A glowing pulse that travels from start to end between t0 and t0+dur (radio signal, message, data,
    a ball being thrown…). arc lifts the middle of the path."""
    a, b = Vector(_vec3(start)), Vector(_vec3(end))
    mid = (a + b) / 2 + Vector((0, 0, arc))
    m = mat(color, emit=color, emit_strength=25)
    out = []
    trail = max(0, min(int(trail), 8))
    _budget["particles"] += trail + 1
    for i in range(int(trail) + 1):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=size * (1 - i / (trail + 2)), segments=16, ring_count=8)
        o = bpy.context.object
        _assign(o, m)
        lag = i * 0.035 * dur
        for f in range(1, frames(DURATION) + 1):
            t = (f - 1) / FPS
            k = (t - t0 - lag) / max(0.01, dur)
            if 0 <= k <= 1:
                o.location = (1 - k) ** 2 * a + 2 * (1 - k) * k * mid + k ** 2 * b
                o.scale = (1, 1, 1)
            else:
                o.location = a if k < 0 else b
                o.scale = (0.001,) * 3
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("scale", frame=f)
        out.append(o)
    return out[0]



# ── effects: what a 3D artist adds on top of real models (fire, smoke, steam, sparks, trails…) ─────────────
def _fade_mat(color, emit=0.0, rough=0.9):
    """A soft material whose opacity follows the object's colour alpha (so each puff can fade on its own)."""
    key = f"fade{color}{emit}{rough}"
    if key in _mats:
        return _mats[key]
    m = bpy.data.materials.new(key)
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*_rgb(color), 1)
    b.inputs["Roughness"].default_value = rough
    if emit:
        b.inputs["Emission Color"].default_value = (*_rgb(color), 1)
        b.inputs["Emission Strength"].default_value = float(emit)
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    lw = nt.nodes.new("ShaderNodeLayerWeight")             # soft, see-through edges: no hard outline
    lw.inputs["Blend"].default_value = 0.6
    inv = nt.nodes.new("ShaderNodeMath")
    inv.operation = "SUBTRACT"
    inv.inputs[0].default_value = 1.0
    nt.links.new(lw.outputs["Facing"], inv.inputs[1])
    sq = nt.nodes.new("ShaderNodeMath")
    sq.operation = "POWER"
    sq.inputs[1].default_value = 2.0
    nt.links.new(inv.outputs[0], sq.inputs[0])
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    nt.links.new(oi.outputs["Alpha"], mul.inputs[0])
    nt.links.new(sq.outputs[0], mul.inputs[1])
    nt.links.new(mul.outputs[0], b.inputs["Alpha"])
    _mats[key] = m
    return m


def _budget_take(n):
    lite = int(ASSETS.get("lite", 0) or 0)
    cap = MAX_PARTICLES if not lite else int(MAX_PARTICLES * (0.45 if lite == 1 else 0.25))
    n = max(1, min(int(n * (1.0 if not lite else 0.5)), cap - _budget["particles"]))
    _budget["particles"] += n
    return n


def _puff(r, m, segs=10):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, segments=segs, ring_count=max(6, segs // 2))
    o = bpy.context.object
    bpy.ops.object.shade_smooth()
    _assign(o, m)
    return o


def _key_hide(o, f):
    o.scale = (0.001,) * 3
    o.keyframe_insert("scale", frame=f)


def _world_path(obj):
    """Where an (animated) object is at every frame."""
    sc = bpy.context.scene
    keep = sc.frame_current
    pts = {}
    for f in range(1, frames(DURATION) + 1):
        sc.frame_set(f)
        pts[f] = obj.matrix_world.translation.copy()
    sc.frame_set(keep)
    return pts


def trail(obj, kind="fire", length=12, size=None, t0=0.0, t1=None, color=None):
    """A trail that follows a MOVING object: kind "fire" (a burning meteor / shooting star / re-entry: white-hot
    head, yellow → orange → red tail) or "glow" (a soft glowing streak in `color`). Call it AFTER animating obj."""
    t1 = DURATION if t1 is None else t1
    path = _world_path(obj)
    lo, hi = _bounds([obj] if obj.type == "MESH" else _meshes_under(obj) or [obj])
    size = size or max(0.05, max(hi - lo) * 0.55)
    n = _budget_take(min(int(length), 18))
    lag = 0.45                                            # frames between segments: overlapping, one smooth streak

    def at(fr):                                          # position at a fractional frame
        a_ = max(1.0, fr)
        f0 = int(a_)
        f1 = min(f0 + 1, max(path))
        return path[f0].lerp(path[f1], a_ - f0)
    fire = ["#fff6d8", "#ffe27a", "#ffb43c", "#ff7a1f", "#e8401a", "#a8240f"]
    out = []
    for i in range(n):
        k = i / max(1, n - 1)
        col = fire[min(len(fire) - 1, int(k * len(fire)))] if kind == "fire" else (color or "#bfe6ff")
        o = _puff(size * (1 - 0.75 * k), mat(col, emit=col, emit_strength=(30 if kind == "fire" else 12) * (1 - 0.6 * k)))
        for f in range(1, frames(DURATION) + 1):
            t = (f - 1) / FPS
            src = f - i * lag
            moving = (path[f] - path[max(1, f - 1)]).length > 1e-4 or (at(src) - path[f]).length > 1e-4
            if t < t0 or t > t1 or not moving:
                _key_hide(o, f)
                o.location = path[f]
                o.keyframe_insert("location", frame=f)
                continue
            jit = Vector((_rng.uniform(-1, 1), _rng.uniform(-1, 1), _rng.uniform(-1, 1))) * size * 0.25 * k
            o.location = at(src) + jit
            s = (1 - 0.75 * k) * (0.85 + 0.3 * _rng.random() if kind == "fire" else 1)
            o.scale = (s, s, s)
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("scale", frame=f)
        out.append(o)
    return out[0] if out else None


def _attach(child, parent):
    """Parents child to parent without moving it on screen (keeps its world position, rotation and size)."""
    mw = child.matrix_world.copy()
    child.parent = parent
    child.matrix_world = mw


def tail(obj, away=(0, 1, 0), length=4.0, width=None, color="#bfe6ff", dust_color="#ffe7b0"):
    """A comet's tails: a long, straight blue gas tail and a curved yellowish dust tail, pointing `away`
    (away from the Sun). They stay attached to obj wherever it moves."""
    bpy.context.view_layer.update()
    lo, hi = _bounds(_meshes_under(obj) or [obj])
    r = max(hi - lo) / 2 or 0.5
    width = width or r * 1.6
    d = Vector(_vec3(away)).normalized()
    made = []
    for col, ln, wd, bend in ((color, length, width, 0.0), (dust_color, length * 0.75, width * 1.3, 0.35)):
        m = bpy.data.materials.new("tail")
        nt = m.node_tree
        b = nt.nodes.get("Principled BSDF")
        b.inputs["Base Color"].default_value = (*_rgb(col), 1)
        b.inputs["Emission Color"].default_value = (*_rgb(col), 1)
        b.inputs["Emission Strength"].default_value = 6.0
        b.inputs["Emission Strength"].default_value = 3.0
        tc = nt.nodes.new("ShaderNodeTexCoord")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        ramp = nt.nodes.new("ShaderNodeValToRGB")          # bright at the head, fading to nothing at the end
        ramp.color_ramp.elements[0].color = (0.55, 0.55, 0.55, 1)
        ramp.color_ramp.elements[1].position = 0.95
        ramp.color_ramp.elements[1].color = (0, 0, 0, 1)
        nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
        nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
        lw = nt.nodes.new("ShaderNodeLayerWeight")         # soft edges: see-through at the sides
        lw.inputs["Blend"].default_value = 0.5
        inv = nt.nodes.new("ShaderNodeMath")
        inv.operation = "SUBTRACT"
        inv.inputs[0].default_value = 1.0
        nt.links.new(lw.outputs["Facing"], inv.inputs[1])
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        nt.links.new(ramp.outputs["Color"], mul.inputs[0])
        nt.links.new(inv.outputs[0], mul.inputs[1])
        nt.links.new(mul.outputs[0], b.inputs["Alpha"])
        bpy.ops.mesh.primitive_cone_add(vertices=32, radius1=r * 0.8, radius2=wd, depth=ln, end_fill_type="NOTHING")
        o = bpy.context.object
        bpy.ops.object.shade_smooth()
        _assign(o, m)
        z = Vector((0, 0, 1))
        dirv = (d + Vector((0.0, 0.0, bend))).normalized() if bend else d
        o.rotation_mode = "QUATERNION"
        o.rotation_quaternion = z.rotation_difference(dirv)
        o.location = obj.matrix_world.translation + dirv * (ln / 2 + r * 0.3)
        bpy.context.view_layer.update()
        _attach(o, obj)
        made.append(o)
    coma = _puff(r * 1.6, _fade_mat("#e4f4ff", emit=1.0, rough=1.0), 24)   # the soft glowing haze round the head
    coma.color = (1, 1, 1, 0.15)
    coma.location = obj.matrix_world.translation
    bpy.context.view_layer.update()
    _attach(coma, obj)
    return made[0]


def smoke(loc, t0=0.0, t1=None, kind="smoke", rate=5, rise=1.2, size=0.25, drift=(0.15, 0, 0), color=None):
    """Rising puffs that grow and fade: kind "smoke" (grey), "steam" (white, fades fast), "dust" (tan)."""
    t1 = DURATION if t1 is None else t1
    col = color or {"smoke": "#8a8a8a", "steam": "#f4f7fa", "dust": "#c8a878"}.get(kind, "#8a8a8a")
    life = 1.6 if kind != "steam" else 1.1
    n = _budget_take(max(4, min(24, int(rate * life * 1.5))))
    m = _fade_mat(col)
    a, dr = Vector(_vec3(loc)), Vector(_vec3(drift))
    for i in range(n):
        o = _puff(size, m, 12)
        off = i / n * life
        side = Vector((_rng.uniform(-1, 1), _rng.uniform(-1, 1), 0)) * size * 0.6
        for f in range(1, frames(DURATION) + 1):
            t = (f - 1) / FPS
            age = (t - t0 - off) % life if t >= t0 + off else -1
            if age < 0 or t > t1 + life:
                _key_hide(o, f)
                o.color = (1, 1, 1, 0)
                o.keyframe_insert("color", frame=f)
                continue
            k = age / life
            o.location = a + side + Vector((0, 0, rise * k)) + dr * k
            s = 1 + 2.2 * k
            o.scale = (s, s, s)
            o.color = (1, 1, 1, (0.75 if kind != "steam" else 0.6) * (1 - k) * min(1, k * 6))
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("scale", frame=f)
            o.keyframe_insert("color", frame=f)
    return o


def steam(loc, t0=0.0, t1=None, rate=6, size=0.12, rise=0.8):
    """White steam rising (a kettle, a hot cup, boiling water, a hot pipe)."""
    return smoke(loc, t0, t1, kind="steam", rate=rate, rise=rise, size=size, drift=(0.05, 0, 0))


def sparks(loc, t0=0.0, count=18, color="#ffc861", speed=2.5, life=0.8, every=0.0):
    """A burst of glowing sparks flying out and falling (welding, an impact, a meteor breaking up, fire).
    every > 0 repeats the burst every `every` seconds."""
    n = _budget_take(min(int(count), 30))
    a = Vector(_vec3(loc))
    m = mat(color, emit=color, emit_strength=25)
    for i in range(n):
        o = _puff(0.025 * max(1, speed / 2.5), m, 8)
        v = Vector((_rng.uniform(-1, 1), _rng.uniform(-1, 1), _rng.uniform(0.2, 1.2))).normalized() * speed * _rng.uniform(0.5, 1)
        for f in range(1, frames(DURATION) + 1):
            t = (f - 1) / FPS
            age = t - t0
            if every and age > 0:
                age = age % every
            if age < 0 or age > life:
                _key_hide(o, f)
                continue
            o.location = a + v * age + Vector((0, 0, -4.9 * age * age))
            s = 1 - age / life
            o.scale = (s, s, s)
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("scale", frame=f)
    return o


def _flame_mat(col, strength):
    key = f"flame{col}{strength}"
    if key in _mats:
        return _mats[key]
    m = bpy.data.materials.new(key)
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*_rgb(col), 1)
    b.inputs["Emission Color"].default_value = (*_rgb(col), 1)
    b.inputs["Emission Strength"].default_value = strength
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")              # solid at the bottom, fading out at the tip
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = (1, 1, 1, 1)
    ramp.color_ramp.elements[1].color = (0, 0, 0, 1)
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], b.inputs["Alpha"])
    _mats[key] = m
    return m


def flame(loc, size=0.3, t0=0.0, t1=None):
    """A flickering flame (a candle, a burner, a campfire, a rocket engine when rotated): teardrop shapes,
    orange outside, yellow-white inside, fading out at the tip."""
    t1 = DURATION if t1 is None else t1
    a = Vector(_vec3(loc))
    parts = []
    for col, k, st in (("#ff5a14", 1.0, 14), ("#ffb02e", 0.68, 22), ("#fff1b8", 0.38, 34)):
        r = size * k
        bpy.ops.mesh.primitive_uv_sphere_add(radius=r, segments=24, ring_count=16)
        o = bpy.context.object
        for v in o.data.vertices:                               # pull the top into a tip: a teardrop
            if v.co.z > 0:
                h = v.co.z / r
                v.co.x *= 1 - 0.85 * h
                v.co.y *= 1 - 0.85 * h
                v.co.z *= 2.6
        bpy.ops.object.shade_smooth()
        _assign(o, _flame_mat(col, st))
        parts.append(o)
        for f in range(1, frames(DURATION) + 1, 2):
            t = (f - 1) / FPS
            if t < t0 or t > t1:
                _key_hide(o, f)
                continue
            w = 0.9 + 0.12 * _rng.random()
            o.scale = (w, w, 0.9 + 0.25 * _rng.random())
            o.location = a + Vector((_rng.uniform(-1, 1) * 0.03 * size, _rng.uniform(-1, 1) * 0.03 * size, r * 0.9))
            o.keyframe_insert("scale", frame=f)
            o.keyframe_insert("location", frame=f)
    return parts[0]


def drops(center=(0, 0, 4), area=(4, 4), t0=0.0, t1=None, count=40, speed=7.0, color="#a9d6ff"):
    """Falling drops (rain, a dripping tap when area is tiny)."""
    t1 = DURATION if t1 is None else t1
    n = _budget_take(min(int(count), 60))
    c = Vector(_vec3(center))
    m = mat(color, emit=color, emit_strength=2, alpha=0.8)
    h = c.z
    for i in range(n):
        o = _puff(0.02, m, 8)
        o.scale = (1, 1, 4)
        x, y = _rng.uniform(-area[0] / 2, area[0] / 2), _rng.uniform(-area[1] / 2, area[1] / 2)
        fall = h / speed
        off = _rng.uniform(0, fall)
        for f in range(1, frames(DURATION) + 1):
            t = (f - 1) / FPS
            if t < t0 or t > t1:
                _key_hide(o, f)
                continue
            k = ((t - t0 + off) % fall) / fall
            o.location = (c.x + x, c.y + y, h * (1 - k))
            o.scale = (1, 1, 4)
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("scale", frame=f)
    return o


def splash(loc, t0=0.0, count=14, color="#a9d6ff", size=1.0):
    """Water splashing up and out from a point (something dropped in water, a wave hitting)."""
    n = _budget_take(min(int(count), 24))
    a = Vector(_vec3(loc))
    m = mat(color, emit=color, emit_strength=2, alpha=0.85)
    for i in range(n):
        o = _puff(0.035 * size, m, 8)
        ang = i / n * 2 * math.pi
        v = Vector((math.cos(ang), math.sin(ang), 0)) * _rng.uniform(0.6, 1.2) * size + Vector((0, 0, _rng.uniform(1.5, 2.6) * size))
        for f in range(1, frames(DURATION) + 1):
            age = (f - 1) / FPS - t0
            if age < 0 or age > 0.9:
                _key_hide(o, f)
                continue
            o.location = a + v * age + Vector((0, 0, -4.9 * age * age))
            o.scale = (1, 1, 1)
            o.keyframe_insert("location", frame=f)
            o.keyframe_insert("scale", frame=f)
    return o


def lightning(start, end, t0=0.0, flashes=2, color="#e8f1ff", width=0.05):
    """A jagged lightning bolt from start to end that flashes on at t0 (with a light flash)."""
    a, b = Vector(_vec3(start)), Vector(_vec3(end))
    pts = [a]
    for i in range(1, 9):
        k = i / 9
        p = a.lerp(b, k)
        pts.append(p + Vector((_rng.uniform(-1, 1), _rng.uniform(-1, 1), 0)) * (a - b).length * 0.06)
    pts.append(b)
    cu = bpy.data.curves.new("bolt", "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = width
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for p, q in zip(sp.points, pts):
        p.co = (q.x, q.y, q.z, 1)
    o = bpy.data.objects.new("bolt", cu)
    bpy.context.scene.collection.objects.link(o)
    o.data.materials.append(mat(color, emit=color, emit_strength=60))
    lt = point_light((a + b) / 2, power=0, color=color, radius=0.5)
    for f in range(1, frames(DURATION) + 1):
        t = (f - 1) / FPS - t0
        on = any(0 <= t - j * 0.18 < 0.07 for j in range(int(flashes)))
        o.hide_render = not on
        o.keyframe_insert("hide_render", frame=f)
        lt.data.energy = 6000 if on else 0
        lt.data.keyframe_insert("energy", frame=f)
    return o


def light_rays(start, end, count=5, color="#fff2c4", width=0.12, strength=3.0):
    """Soft beams of light from start towards end (sunlight through air or a window, a torch beam)."""
    a, b = Vector(_vec3(start)), Vector(_vec3(end))
    m = _fade_mat(color, emit=strength, rough=1.0)
    first = None
    for i in range(int(min(count, 8))):
        off = Vector((_rng.uniform(-1, 1), _rng.uniform(-1, 1), _rng.uniform(-1, 1))) * width * 3
        p, q = a + off, b + off * 2
        d = q - p
        bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=width, depth=d.length)
        o = bpy.context.object
        _assign(o, m)
        o.rotation_mode = "QUATERNION"
        o.rotation_quaternion = Vector((0, 0, 1)).rotation_difference(d.normalized())
        o.location = (p + q) / 2
        o.color = (1, 1, 1, 0.25)
        first = first or o
    return first



def xray(obj, color="#9fdcff", edge=1.0, inside=0.06):
    """A see-through 'x-ray' look for a whole object (or model handle): faint body, bright outline edges. Shows
    what's inside (pipes, parts, flows) clearly and renders FAST (no glass). Put bright flows inside it."""
    m = bpy.data.materials.new("xray")
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*_rgb(color), 1)
    b.inputs["Emission Color"].default_value = (*_rgb(color), 1)
    b.inputs["Emission Strength"].default_value = 0.8 * edge
    wf = None
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.08
    mp = nt.nodes.new("ShaderNodeMapRange")
    mp.inputs["To Min"].default_value = inside
    mp.inputs["To Max"].default_value = 0.6
    nt.links.new(lw.outputs["Facing"], mp.inputs["Value"])
    nt.links.new(mp.outputs["Result"], b.inputs["Alpha"])
    targets = [obj] if obj.type == "MESH" else _meshes_under(obj)
    for o in targets:
        o.data.materials.clear()
        o.data.materials.append(m)
        if len(o.data.polygons) < 5000:                    # crisp outline edges on simple shapes
            w = o.modifiers.new("xray_edges", "WIREFRAME")
            w.thickness = 0.006
            w.use_replace = False
            w.material_offset = 1
            o.data.materials.append(mat(color, emit=color, emit_strength=3))
    _ = wf
    return obj

def planet(key, radius=1.0, loc=(0, 0, 0), spin=12.0, atmosphere=None):
    """A real globe from a real NASA map (Earth, Moon, Mars, Jupiter…) given as a ready model. spin = degrees
    per second. atmosphere = a hex colour for a thin glowing air layer (Earth: "#7fb8ff"); None = automatic."""
    path = ASSETS.get("models", {}).get(key)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, segments=96, ring_count=48, location=_vec3(loc))
    o = bpy.context.object
    o.name = key
    bpy.ops.object.shade_smooth()
    m = bpy.data.materials.new(f"planet_{key}")
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Roughness"].default_value = 0.85
    if path:
        img = nt.nodes.new("ShaderNodeTexImage")
        img.image = bpy.data.images.load(path, check_existing=True)
        nt.links.new(img.outputs["Color"], b.inputs["Base Color"])
    else:
        b.inputs["Base Color"].default_value = (*_rgb("#6f8fb0"), 1)
    o.data.materials.append(m)
    if atmosphere is None and "earth" in key.lower():
        atmosphere = "#7fb8ff"
    if atmosphere:
        bpy.ops.mesh.primitive_uv_sphere_add(radius=radius * 1.025, segments=64, ring_count=32, location=_vec3(loc))
        air = bpy.context.object
        bpy.ops.object.shade_smooth()
        am = bpy.data.materials.new("air")
        ant = am.node_tree
        ab = ant.nodes.get("Principled BSDF")
        ab.inputs["Base Color"].default_value = (*_rgb(atmosphere), 1)
        ab.inputs["Emission Color"].default_value = (*_rgb(atmosphere), 1)
        ab.inputs["Emission Strength"].default_value = 1.5
        lw = ant.nodes.new("ShaderNodeLayerWeight")         # glows at the edge, clear in the middle
        lw.inputs["Blend"].default_value = 0.5
        pw = ant.nodes.new("ShaderNodeMath")
        pw.operation = "POWER"
        pw.inputs[1].default_value = 3.0
        ant.links.new(lw.outputs["Facing"], pw.inputs[0])
        ant.links.new(pw.outputs[0], ab.inputs["Alpha"])
        air.data.materials.append(am)
        air.parent = o
        air.matrix_parent_inverse = o.matrix_world.inverted()
    if spin:
        o.rotation_euler = (math.radians(23.4) if "earth" in key.lower() else 0, 0, 0)
        o.keyframe_insert("rotation_euler", frame=1)
        o.rotation_euler.z = math.radians(spin * DURATION)
        o.keyframe_insert("rotation_euler", frame=frames(DURATION))
        for fc in _fcurves(o):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
    _actors.append(o)
    return o

def counter(start, end, t0=0.0, t1=None, loc=(0, 0, 2), size=0.6, decimals=0, prefix="", suffix="",
            color="#ffffff", steps=30):
    """A number that counts from start to end on screen (distance, time, temperature, money…)."""
    t1 = DURATION if t1 is None else t1
    n = max(2, min(int(steps), 60))
    m = mat(color, emit=color, emit_strength=4)
    objs = []
    for i in range(n):
        k = i / (n - 1)
        k = 1 - (1 - k) ** 3        # ease out: fast at first, settles on the final value
        v = start + (end - start) * k
        o = text(f"{prefix}{v:,.{int(decimals)}f}{suffix}", size=size, loc=loc, m=m)
        f_on = frames(t0 + (t1 - t0) * i / (n - 1)) if i else 1
        f_off = frames(t0 + (t1 - t0) * (i + 1) / (n - 1)) if i < n - 1 else frames(DURATION) + 1
        for f, hidden in ((1, True), (f_on, False), (f_off, True)):
            if i == 0 and f == 1:
                hidden = False
            o.hide_render = hidden
            o.keyframe_insert("hide_render", frame=f)
        objs.append(o)
    return objs[-1]


def _vis(o, t, visible_after):
    for x in [o] + list(o.children_recursive):
        x.hide_render = visible_after
        x.keyframe_insert("hide_render", frame=1)
        x.hide_render = not visible_after
        x.keyframe_insert("hide_render", frame=max(1, frames(t)))


def show(o, t):
    """o is invisible until time t (s), then appears."""
    _vis(o, t, True)


def hide(o, t):
    """o is visible until time t (s), then disappears."""
    _vis(o, t, False)


def follow(o, points, t0=0.0, t1=None, turn=True):
    """Moves o along a path of (x, y, z) points between t0 and t1 (a car driving, a plane flying, a ball…)."""
    t1 = DURATION if t1 is None else t1
    pts = [Vector(_vec3(p)) for p in points]
    if len(pts) < 2:
        return o
    seg = [(pts[i + 1] - pts[i]).length for i in range(len(pts) - 1)]
    total = sum(seg) or 1
    acc = 0.0
    for i, p in enumerate(pts):
        t = t0 + (t1 - t0) * (acc / total)
        o.location = p
        o.keyframe_insert("location", frame=frames(t))
        if turn and i < len(pts) - 1:
            d = pts[i + 1] - p
            o.rotation_euler.z = math.atan2(d.y, d.x) + math.pi / 2
            o.keyframe_insert("rotation_euler", frame=frames(t))
        if i < len(seg):
            acc += seg[i]
    return o


# ── camera ───────────────────────────────────────────────────────────────────
def _look_at(o, target):
    d = Vector(target) - Vector(o.location)
    o.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def _bounds(objs):
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in objs:
        if o.type not in ("MESH", "CURVE", "FONT"):
            continue
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            lo = Vector(map(min, lo, w))
            hi = Vector(map(max, hi, w))
    if lo.x > hi.x:
        return Vector((-1, -1, 0)), Vector((1, 1, 2))
    return lo, hi


SHOT_SIZE = {"close": 1.0, "medium": 1.7, "wide": 2.8}


def camera(target=None, distance="auto", height=0.18, move="orbit", angle=-60.0, sweep=35.0,
           lens=30, subject=None, shot="close"):
    """Adds the camera and its move. The camera FRAMES ITSELF from the real size of `subject` (the thing the
    voice talks about; default = the real models/people in the scene): shot "close" = it fills the safe area,
    "medium" = with some surroundings, "wide" = where-are-we. height = 0 (eye level) … 1 (overhead).
    move: orbit | dolly_in | dolly_out | pan_left | pan_right | crane_up | crane_down | static | push_orbit.
    angle = where the camera starts around the subject (degrees, -90 = front). A number for distance is
    only a hint: it is kept within 0.75-1.4x of the automatic framing so nothing ends up tiny or cut off."""
    global _cam
    sc = bpy.context.scene
    hint = None if distance == "auto" else float(distance)
    distance = "auto"
    lens = max(22, min(70, float(lens)))
    if subject is None and _actors:                # default subject: the real things, never the whole set
        subject = [a for a in _actors if a is not None and not a.get("kit_bg")]
    cd = bpy.data.cameras.new("Cam")
    cd.lens, cd.sensor_fit = lens, "VERTICAL"
    cd.shift_y = -0.05           # subject sits a little above centre: under the title, above the captions
    cd.clip_end = 2000
    _cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(_cam)
    sc.camera = _cam
    objs = _as_list(subject)
    objs = [m for r in objs for m in (_meshes_under(r) or [r])] if objs else _scene_objs(sc)   # model() handles → their meshes
    mf = _measure_frame(sc, objs)         # first moment the subject is at full size (after any pop-in)
    sc.frame_set(mf)
    bpy.context.view_layer.update()
    lo, hi = _bounds(objs)
    centre = Vector(target) if target is not None else (lo + hi) / 2     # aims at the subject unless told otherwise
    radius = max(0.02, (hi - lo).length / 2)      # small things (an ice cube, a coin) get a truly close shot
    cd.clip_start = max(0.002, min(0.1, radius * 0.05))
    auto = distance == "auto"
    if auto:
        hfov = 2 * math.atan(cd.sensor_height * (sc.render.resolution_x / sc.render.resolution_y) / 2 / lens)
        distance = radius / math.sin(hfov / 2) * 0.95
    distance = float(distance)
    tgt = bpy.data.objects.new("CamTarget", None)
    sc.collection.objects.link(tgt)
    tgt.location = centre
    c = _cam.constraints.new("TRACK_TO")
    c.target, c.track_axis, c.up_axis = tgt, "TRACK_NEGATIVE_Z", "UP_Y"
    el = math.radians(5 + 80 * max(0.0, min(1.0, height)))

    def pos(az, dist, elev):
        a = math.radians(az)
        return centre + Vector((math.cos(a) * math.cos(elev), math.sin(a) * math.cos(elev), math.sin(elev))) * dist

    D = DURATION
    plan = {
        "orbit": [(0, angle, distance, el), (D, angle + sweep, distance, el)],
        "push_orbit": [(0, angle, distance * 1.15, el), (D, angle + sweep, distance * 0.85, el)],
        "dolly_in": [(0, angle, distance * 1.25, el), (D, angle + 5, distance * 0.8, el)],
        "dolly_out": [(0, angle, distance * 0.8, el), (D, angle - 5, distance * 1.2, el)],
        "pan_left": [(0, angle + sweep / 2, distance, el), (D, angle - sweep / 2, distance, el)],
        "pan_right": [(0, angle - sweep / 2, distance, el), (D, angle + sweep / 2, distance, el)],
        "crane_up": [(0, angle, distance, el * 0.4), (D, angle + 8, distance, min(1.4, el * 1.6 + 0.2))],
        "crane_down": [(0, angle, distance, min(1.4, el * 1.6 + 0.2)), (D, angle - 8, distance, el * 0.5)],
        "static": [(0, angle, distance, el), (D, angle + 2, distance * 0.98, el)],
    }.get(move, None) or [(0, angle, distance, el), (D, angle + sweep, distance, el)]
    if auto:      # fit the subject inside the 9:16 safe zone at every key position of the move
        (_, a0, d0, e0), (_, a1, d1, e1) = plan[0], plan[-1]
        mid = (lambda s: pos((a0 + a1) / 2, (d0 + d1) / 2 * s, (e0 + e1) / 2), 1.0)
        ends = [(lambda s, a=az_, d=d_, e=e_: pos(a, d * s, e), 1.2) for _, az_, d_, e_ in plan]
        k = _safe_fit(_cam, objs, [mid] + ends)      # middle of the move fits exactly; the ends may drift a little
        k *= SHOT_SIZE.get(str(shot), 1.0)
        if hint is not None:                          # the director's number, kept near the automatic framing
            k *= max(0.75, min(1.4, hint / max(1e-3, distance * k)))
        plan = [(t, az, d * k, e) for t, az, d, e in plan]
        distance *= k
    for t, az, dist, e in plan:
        key(_cam, t, loc=tuple(pos(az, dist, e)))
    _cam_info.update(centre=Vector(centre), distance=distance, angle=float(angle), el=el, lens=lens, move=move,
                     objs=objs, frame=mf)
    return _cam


def _measure_frame(sc, objs):
    """The earliest frame where the subject has (almost) its full size: things that pop in or grow are
    measured once they're there, things that travel are measured near the start."""
    f0, f1 = sc.frame_start, sc.frame_end
    fr = sorted({f0 + round((f1 - f0) * k / 8) for k in range(9)})
    sizes = []
    for f in fr:
        sc.frame_set(f)
        lo, hi = _bounds(objs)
        sizes.append((hi - lo).length)
    top = max(sizes) or 1.0
    return next(f for f, s in zip(fr, sizes) if s >= 0.9 * top)


# Where key things must stay so the app's buttons never cover them (fractions of the frame): 10%-90% of
# the width, 15%-80% of the height from the top. The title card sits in the top ~7% of that box, so 3D
# subjects start just below it (22% from the top).
SAFE_X = (0.10, 0.90)
SAFE_Y = (0.20, 0.70)      # measured from the bottom (Blender's camera view counts up from the bottom)


def _scene_objs(sc):
    return [o for o in sc.objects if o.type in ("MESH", "CURVE", "FONT") and o.dimensions.length < 150
            and not o.hide_render and not o.get("kit_bg") and o.location.length < 60]


def _corners(objs, cap=2500):
    """Points that outline the subject: real mesh vertices (sampled) where possible, so round shapes aren't
    treated like their much bigger bounding box; box corners for anything else."""
    meshes = [o for o in objs if o.type == "MESH" and o.data and len(o.data.vertices)]
    total = sum(len(o.data.vertices) for o in meshes)
    step = max(1, total // cap)
    pts = []
    for o in meshes:
        mw = o.matrix_world
        vs = o.data.vertices
        pts += [mw @ vs[i].co for i in range(0, len(vs), step)]
    others = [o for o in objs if o not in meshes]
    if others:
        lo, hi = _bounds(others)
        pts += [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    if not pts:
        lo, hi = _bounds(objs)
        pts = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    return pts


def _safe_fit(cam, objs, positions) -> float:
    """Distance multiplier so the subject stays inside the safe zone from the camera positions given
    (positions = functions scale -> location, or (function, tolerance) pairs where tolerance > 1 lets that
    position overflow the box a little). Never moves closer than planned by more than 30%."""
    positions = [p if isinstance(p, tuple) else (p, 1.0) for p in positions]
    sc = bpy.context.scene
    pts = _corners(objs)
    s = 1.0
    for _ in range(4):
        need = 0.0
        for p, tol in positions:
            cam.location = p(s)
            bpy.context.view_layer.update()
            for c in pts:
                v = world_to_camera_view(sc, cam, c)
                if v.z <= 0:
                    need = max(need, 1.5)
                    continue
                cx, cy = (SAFE_X[0] + SAFE_X[1]) / 2, 0.5 - cam.data.shift_y
                hx = (SAFE_X[1] - SAFE_X[0]) / 2
                up, down = SAFE_Y[1] - cy, cy - SAFE_Y[0]
                need = max(need, max(abs(v.x - cx) / hx, (v.y - cy) / up if v.y > cy else (cy - v.y) / down) / tol)
        if 0.97 <= need <= 1.03:
            break
        s *= max(0.85, min(1.6, need))
        s = max(0.7, min(3.0, s))
    return s


def close_up(subject, angle=40.0):
    """Choose what the close-up camera angle shows (an object or a list of objects). Scenes longer than
    ~2.5 s automatically cut to a second angle partway through; without close_up() it moves in on the centre."""
    global _close
    _close = (_as_list(subject), float(angle))
    return subject


def _add_shots(sc):
    """Adds a different camera angle after each cut time in ASSETS["cuts"] (seconds, this clip's own time):
    wide → close-up → wide from the other side. One scene, several cameras, switched with timeline markers."""
    global _shots
    cuts = sorted(float(c) for c in (ASSETS.get("cuts") or []) if 0.4 < float(c) < DURATION - 0.4)
    _shots = [(_cam, 0.0, cuts[0] if cuts else DURATION)]
    if not cuts or _cam is None or not _cam_info:
        return
    m = sc.timeline_markers.new("shot0", frame=sc.frame_start)
    m.camera = _cam
    sc.frame_set(_cam_info.get("frame", sc.frame_start))   # same moment as the main camera; the rig follows later
    info = _cam_info
    for k, t0 in enumerate(cuts, start=1):
        t1 = cuts[k] if k < len(cuts) else DURATION
        cd = bpy.data.cameras.new(f"Cam{k}")
        cd.lens, cd.sensor_fit, cd.shift_y, cd.clip_end = info["lens"], "VERTICAL", _cam.data.shift_y, 2000
        cam = bpy.data.objects.new(f"Cam{k}", cd)
        sc.collection.objects.link(cam)
        tgt = bpy.data.objects.new(f"CamTarget{k}", None)
        sc.collection.objects.link(tgt)
        c = cam.constraints.new("TRACK_TO")
        c.target, c.track_axis, c.up_axis = tgt, "TRACK_NEGATIVE_Z", "UP_Y"
        close = k % 2 == 1
        if close:
            objs, turn = (_close if _close else (None, 40.0))
            turn = turn if k % 4 == 1 else -turn
            objs = [m for r in (objs or []) for m in (_meshes_under(r) or [r])] or None
            if objs:
                lo, hi = _bounds(objs)
                centre = (lo + hi) / 2
                hfov = 2 * math.atan(cd.sensor_height * (sc.render.resolution_x / sc.render.resolution_y) / 2 / cd.lens)
                base = max(0.25, (hi - lo).length / 2) / math.sin(hfov / 2)
            else:
                objs, centre = None, Vector(info["centre"])
                base = info["distance"] * 0.6
            az, el, d0, d1 = info["angle"] + turn, info["el"] * 0.8, 1.08, 0.94
        else:      # back to a wide view, from the other side, slowly rising
            objs, centre = info["objs"], Vector(info["centre"])
            az, el, d0, d1 = info["angle"] - 45, info["el"], 1.05, 1.0
            base = info["distance"]
        tgt.location = centre

        def pos(scale, a=az, e=el, ctr=centre, b=base):
            r = math.radians(a)
            return ctr + Vector((math.cos(r) * math.cos(e), math.sin(r) * math.cos(e), math.sin(e))) * b * scale
        if objs:      # frame the close-up subject inside the safe zone too
            k_fit = _safe_fit(cam, objs, [lambda s: pos(s * (d0 + d1) / 2), (lambda s: pos(s * d1), 1.15)])
            base *= k_fit * (1.3 if close else 1.0)    # a close-up keeps room around the subject for the action
        key(cam, t0, loc=tuple(pos(d0)))
        key(cam, t1, loc=tuple(pos(d1) + Vector((0, 0, 0.0 if close else 0.15 * base))))
        mk = sc.timeline_markers.new(f"shot{k}", frame=frames(t0))
        mk.camera = cam
        _shots.append((cam, t0, t1))
    _shots[0] = (_cam, 0.0, cuts[0])


def _face_cameras(o):
    """Label turns to face whichever camera is live (one TRACK_TO per camera, switched on at its cut)."""
    prefs = bpy.context.preferences.edit
    old = prefs.keyframe_new_interpolation_type
    prefs.keyframe_new_interpolation_type = "CONSTANT"
    try:
        cons = []
        for cam, _, _ in _shots:
            c = o.constraints.new("TRACK_TO")
            c.target, c.track_axis, c.up_axis = cam, "TRACK_Z", "UP_Y"
            cons.append(c)
        if len(cons) > 1:
            for j, (_, t0, _) in enumerate(_shots):
                f = bpy.context.scene.frame_start if j == 0 else frames(t0)
                for i, c in enumerate(cons):
                    c.influence = 1.0 if i == j else 0.0
                    c.keyframe_insert("influence", frame=f)
    finally:
        prefs.keyframe_new_interpolation_type = old


# ── finish & render (called by the runner) ───────────────────────────────────
def _bg(*objs):
    for o in objs:
        if o is not None:
            o["kit_bg"] = True
    return objs[0] if len(objs) == 1 else objs


def stage(kind="table", time=None):
    """A ready, tested, well-lit SET with real surfaces. Call it once at the start of a scene instead of
    building floors, walls, ground and sky yourself. Returns the height (z) of the surface to put things on.
    kind: table (wooden table, soft backdrop) | kitchen (counter with marble top, tiled wall) | room (floor,
    walls, daylight) | road (asphalt road with lane lines, kerbs, pavement, grass) | outdoor (grass, real sky) |
    studio (seamless backdrop) | night_street (the road at night) | space.
    time: day | sunset | overcast | night (outdoor sets; default day)."""
    kind = str(kind).lower()
    if kind in ("night_street", "street_night"):
        kind, time = "road", "night"
    if kind == "space":
        sky("space")
        return 0.0
    if kind in ("table", "tabletop", "desk"):
        sky("indoor")
        _bg(plane((30, 30), loc=(0, 0, 0), m=mat("wood", color="#6b4f3a")))
        _bg(box((3.2, 1.6, 0.06), loc=(0, 0.3, 0.75), m=mat("wood"), bevel=0.01))
        _bg(plane((30, 12), loc=(0, 2.2, 3), rot=(90, 0, 0), m=mat("plaster", color="#8f8a83")))
        return 0.78
    if kind in ("kitchen", "counter"):
        sky("indoor")
        _bg(plane((30, 30), loc=(0, 0, 0), m=mat("tiles", color="#d9d4cb")))
        _bg(box((3.4, 0.7, 0.88), loc=(0, 0.35, 0.44), m=mat("wood", color="#5e4636"), bevel=0.01))
        _bg(box((3.5, 0.74, 0.04), loc=(0, 0.33, 0.9), m=mat("granite", color="#55524e"), bevel=0.006))
        _bg(plane((3.5, 0.7), loc=(0, 0.71, 1.27), rot=(90, 0, 0), m=mat("tiles", color="#8aa3ad")))
        _bg(plane((30, 12), loc=(0, 0.72, 4), rot=(90, 0, 0), m=mat("plaster", color="#b9b2a6")))
        return 0.92
    if kind in ("room", "living_room", "indoor"):
        sky("indoor")
        _bg(plane((12, 12), loc=(0, 0, 0), m=mat("wood")))
        _bg(plane((12, 5), loc=(0, 3.5, 2.5), rot=(90, 0, 0), m=mat("plaster", color="#a9b3a6")))
        _bg(plane((12, 5), loc=(-4.5, 0, 2.5), rot=(90, 0, 90), m=mat("plaster", color="#9fa99c")))
        return 0.0
    if kind in ("road", "street"):
        sky(time or "day")
        ground("grass")
        _bg(plane((300, 7), loc=(0, 0, 0.01), m=mat("asphalt")))
        for x in range(-60, 61, 6):
            _bg(plane((3, 0.14), loc=(x, 0, 0.015), m=mat("#f2f2ee", rough=0.6)))
        for y in (-3.6, 3.6):
            _bg(box((300, 0.2, 0.14), loc=(0, y, 0.07), m=mat("concrete"), bevel=0.01))
            _bg(plane((300, 2.4), loc=(0, y + (1.3 if y > 0 else -1.3), 0.13), m=mat("concrete", color="#bdb8b0")))
        return 0.01
    if kind == "studio":
        sky("studio")
        ground("studio")
        return 0.0
    sky(time or "day")                      # outdoor / garden / park
    ground("grass")
    return 0.0


def _film_light(sc):
    """Film-set lighting on the subject, whatever the director did: a big soft key light beside the camera,
    a softer fill on the other side and a rim light behind, sized and powered from the subject's real size
    and the camera distance. Night scenes stay dark around the subject but the subject is always visible."""
    if ASSETS.get("auto_light") is False or _sky_kind == "space" or not _cam_info.get("objs"):
        return
    objs = _cam_info["objs"]
    try:
        lo, hi = _bounds(objs)
    except Exception:
        return
    centre = (lo + hi) / 2
    radius = max(0.08, (hi - lo).length / 2)
    dist = max(radius * 2.5, float(_cam_info.get("distance", radius * 4)))
    az0 = math.radians(float(_cam_info.get("angle", -60)))
    night = _sky_kind == "night"
    outside = _sky_kind in ("day", "sunset", "sunrise", "overcast")
    base = (14.0 if night else 9.0 if outside else 16.0)
    for name, daz, el, share, size in (("key", 40, 38, 1.0, 1.6), ("fill", -55, 12, 0.4, 2.2),
                                       ("rim", 165, 48, 0.7, 1.0)):
        a = az0 + math.radians(daz)
        e = math.radians(el)
        d = dist * 0.9
        pos = centre + Vector((math.cos(a) * math.cos(e), math.sin(a) * math.cos(e), math.sin(e))) * d
        L = bpy.data.lights.new(f"film_{name}", "AREA")
        L.shape, L.size = "DISK", radius * size * 1.6
        L.energy = base * share * d * d          # same brightness on the subject at any scale
        L.color = (1.0, 0.95, 0.9) if name == "key" else (0.9, 0.95, 1.0) if name == "fill" else (1, 1, 1)
        try:
            L.cycles.cast_shadow = name != "fill"
        except AttributeError:
            pass
        o = bpy.data.objects.new(f"film_{name}", L)
        sc.collection.objects.link(o)
        o.location = pos
        t = o.constraints.new("TRACK_TO")
        tgt = bpy.data.objects.new(f"film_{name}_aim", None)
        sc.collection.objects.link(tgt)
        tgt.location = centre
        t.target, t.track_axis, t.up_axis = tgt, "TRACK_NEGATIVE_Z", "UP_Y"
        o.visible_camera = False                    # the lamp itself never shows in the picture


def finish():
    sc = bpy.context.scene
    _lighten(sc)
    if _cam is None:
        camera()
    _film_light(sc)
    sc.camera = _cam
    _add_shots(sc)
    _follow_subject(sc)
    _validate_shots(sc)
    for o in _labels:
        _face_cameras(o)
    _fit_labels(sc)
    _nudge_labels(sc)
    _separate_labels(sc)
    _hide_cut_off_labels(sc)
    if _physics and sc.rigidbody_world is not None:
        try:
            bpy.ops.ptcache.bake_all(bake=True)
        except Exception:
            pass
    sc.frame_end = max(2, round(DURATION * FPS))


def _fit_labels(sc):
    """Shrinks any label wider than the safe zone (80% of the width), checked through every camera angle."""
    if not _labels or _cam is None:
        return
    aspect = sc.render.resolution_x / sc.render.resolution_y
    limit = SAFE_X[1] - SAFE_X[0]
    shots = _shots or [(_cam, 0.0, DURATION)]
    for o in _labels:
        if o.get("kit_bg"):
            continue
        widest = 0.0
        for cam, t0, t1 in shots:
            half_w = math.tan(math.atan(cam.data.sensor_height / 2 / cam.data.lens)) * aspect
            for t in (t0, (t0 + t1) / 2, t1):
                sc.frame_set(min(sc.frame_end, frames(t)))
                dist = max(0.1, (cam.matrix_world.translation - o.matrix_world.translation).length)
                widest = max(widest, o.dimensions.x / (2 * dist * half_w))
        if widest > limit:
            k = limit / widest
            o.scale = tuple(v * k for v in o.scale)
            ad = o.animation_data
            if ad and ad.action:   # scale keyframes from pop_in: shrink them too
                fcs = getattr(ad.action, "fcurves", None)
                if fcs is None:
                    fcs = [fc for layer in ad.action.layers for strip in layer.strips
                           for bag in strip.channelbags for fc in bag.fcurves]
                for fc in fcs:
                    if fc.data_path == "scale":
                        for kp in fc.keyframe_points:
                            kp.co.y *= k
                            kp.handle_left.y *= k
                            kp.handle_right.y *= k
    sc.frame_set(sc.frame_start)


def _roots(objs):
    out = []
    for o in objs:
        while o.parent is not None:
            o = o.parent
        if o not in out and not o.get("kit_bg"):
            out.append(o)
    return out


def _meshes_under(root):
    out, stack = [], [root]
    while stack:
        o = stack.pop()
        stack += list(o.children)
        if o.type in ("MESH", "CURVE", "FONT") and not o.get("kit_bg"):
            out.append(o)
    return out


def _follow_subject(sc):
    """If the camera's subject travels (a bike rolling away, a car driving off, a ball flying), all the
    cameras ride on a rig that moves with it, so the subject never leaves the frame. Labels that don't
    move by themselves ride along too, so they keep their place on screen."""
    if _cam is None or not _cam_info:
        return
    objs = [o for o in (_cam_info.get("objs") or []) if o.name in bpy.data.objects]
    groups = [m for m in (_meshes_under(r) for r in _roots(objs)) if m]
    if not groups:
        return
    f0, f1 = sc.frame_start, sc.frame_end
    step = max(1, (f1 - f0) // 30)
    fr = list(range(f0, f1 + 1, step))
    if fr[-1] != f1:
        fr.append(f1)

    def centres(f):
        sc.frame_set(f)
        return [(lambda b: (b[0] + b[1]) / 2)(_bounds(g)) for g in groups]
    start = centres(_cam_info.get("frame", f0))      # the cameras were set up for the subject at this moment
    paths = {f: centres(f) for f in fr}
    dist = max(1.0, float(_cam_info.get("distance", 5.0)))
    moving = [i for i in range(len(groups)) if max((paths[f][i] - start[i]).length for f in fr) > 0.15 * dist]
    if not moving:
        sc.frame_set(f0)
        return
    rig = bpy.data.objects.new("CamRig", None)
    sc.collection.objects.link(rig)
    for f in fr:
        off = sum(((paths[f][i] - start[i]) for i in moving), Vector()) / len(moving)
        rig.location = Vector((off.x, off.y, off.z * 0.5))      # follow fully sideways, half as much up/down
        rig.keyframe_insert("location", frame=f)
    sc.frame_set(f0)
    riders = [c for c, _, _ in (_shots or [(_cam, 0, 0)])]
    for cam in list(riders):
        for c in cam.constraints:
            if c.type == "TRACK_TO" and c.target is not None and c.target.type == "EMPTY":
                riders.append(c.target)
    for o in _labels:                     # labels that stay put on their own keep their place on screen
        if o.get("kit_bg") or o.parent is not None:
            continue
        p0 = o.matrix_world.translation.copy()
        sc.frame_set(f1)
        still = (o.matrix_world.translation - p0).length < 1e-3
        sc.frame_set(f0)
        if still:
            riders.append(o)
    for o in riders:
        if o.parent is None:
            o.parent = rig                 # the rig is at the origin at frame 1, so nothing jumps
    _cam_info["follow"] = True


def _visible(sc, cam, objs, margin=0.03) -> bool:
    """Is any of these objects' centre inside the camera's frame right now?"""
    for o in objs:
        lo, hi = _bounds([o])
        v = world_to_camera_view(sc, cam, (lo + hi) / 2)
        if v.z > 0 and margin <= v.x <= 1 - margin and margin <= v.y <= 1 - margin:
            return True
    return False


def _validate_shots(sc):
    """Drops an extra camera angle that doesn't actually show the subject (an empty road, a wall): the
    previous angle simply carries on. No empty frames from cuts."""
    global _shots
    if len(_shots) < 2:
        return
    subj = [m for o in (_cam_info.get("objs") or []) if o.name in bpy.data.objects for m in (_meshes_under(o) or [o])]
    close = [m for o in ((_close or ([], 0))[0] or []) if o.name in bpy.data.objects for m in (_meshes_under(o) or [o])]
    keep = [_shots[0]]
    for cam, t0, t1 in _shots[1:]:
        ok = True
        for t in (t0 + 0.1, (t0 + t1) / 2, max(t0 + 0.1, t1 - 0.05)):
            sc.frame_set(min(sc.frame_end, frames(t)))
            if not (_visible(sc, cam, close) or _visible(sc, cam, subj)):
                ok = False
                break
        if ok:
            keep.append((cam, t0, t1))
        else:
            for m in list(sc.timeline_markers):
                if m.camera == cam:
                    sc.timeline_markers.remove(m)
            pc, p0, _ = keep[-1]
            keep[-1] = (pc, p0, t1)              # the previous angle carries on through this part
    _shots = keep
    sc.frame_set(sc.frame_start)


def _label_box(sc, cam, o):
    """The label's on-screen box (x0, y0, x1, y1 in 0-1, y up) and whether it's in front of the camera."""
    pts = [world_to_camera_view(sc, cam, o.matrix_world @ Vector(c)) for c in o.bound_box]
    if any(p.z <= 0 for p in pts):
        return None
    xs, ys = [p.x for p in pts], [p.y for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _fcurves(o):
    """All animation curves of an object (works with old and new Blender actions)."""
    ad = o.animation_data
    if not ad or not ad.action:
        return []
    fcs = getattr(ad.action, "fcurves", None)
    if fcs is None:
        fcs = [fc for layer in ad.action.layers for strip in layer.strips
               for bag in strip.channelbags for fc in bag.fcurves]
    return list(fcs)


def _shown(o):
    """Is the label actually on screen right now (not hidden, not popped down to nothing)?"""
    return not o.hide_render and max(abs(v) for v in o.matrix_world.to_scale()) > 1e-3


def _move_label(sc, cam, o, dx, dy):
    """Move a label (and its animation keys) by dx, dy in 0-1 screen units of camera `cam`."""
    aspect = sc.render.resolution_x / sc.render.resolution_y
    half_h = math.tan(math.atan(cam.data.sensor_height / 2 / cam.data.lens))
    m = cam.matrix_world.to_3x3()
    depth = world_to_camera_view(sc, cam, o.matrix_world.translation).z
    hh = 2 * depth * half_h
    shift = m @ Vector((dx * hh * aspect, dy * hh, 0))
    if o.parent is not None:
        shift = o.parent.matrix_world.to_3x3().inverted() @ shift
    o.location += shift
    for c in _fcurves(o):                                    # animated label: move its keys as well
        if c.data_path == "location":
            for kp in c.keyframe_points:
                kp.co.y += shift[c.array_index]
                kp.handle_left.y += shift[c.array_index]
                kp.handle_right.y += shift[c.array_index]


def _main_times(n=12):
    t0, t1 = (_shots[0][1], _shots[0][2]) if _shots else (0.0, DURATION)
    return [t0 + (t1 - t0) * (i + 0.5) / n for i in range(n)]


def _peak_frame(sc, cam, o):
    """The moment in the main angle where the label is biggest on screen (after it popped in / grew)."""
    best, best_f = -1.0, None
    for t in _main_times(10):
        f = min(sc.frame_end, frames(t))
        sc.frame_set(f)
        bpy.context.view_layer.update()
        if not _shown(o):
            continue
        box = _label_box(sc, cam, o)
        if box is None:
            continue
        a = (box[2] - box[0]) * (box[3] - box[1])
        if a > best:
            best, best_f = a, f
    return best_f


def _nudge_labels(sc):
    """In the main camera angle, a label that is too wide or sits partly outside the safe zone (under the
    title, under the app's buttons, off a side) is shrunk and moved fully inside it. Checked at the moment
    the label is biggest, so labels that pop in or grow later are caught too."""
    if not _labels or _cam is None:
        return
    cam = _cam
    bx0, by0, bx1, by1 = SAFE_X[0] + 0.02, SAFE_Y[0] + 0.02, SAFE_X[1] - 0.02, SAFE_Y[1] - 0.02
    for o in _labels:
        if o.get("kit_bg"):
            continue
        f = _peak_frame(sc, cam, o)
        if f is None:
            continue
        sc.frame_set(f)
        for _ in range(3):
            bpy.context.view_layer.update()
            box = _label_box(sc, cam, o)
            if box is None:
                break
            x0, y0, x1, y1 = box
            w, h = x1 - x0, y1 - y0
            k = min(1.0, (bx1 - bx0) / max(w, 1e-6), (by1 - by0) / max(h, 1e-6))
            if k < 0.999:                                    # too big for the safe zone → shrink
                o.scale = tuple(v * k * 0.97 for v in o.scale)
                for c in _fcurves(o):                        # popping label: shrink its scale keys too
                    if c.data_path == "scale":
                        for kp in c.keyframe_points:
                            for a in (kp.co, kp.handle_left, kp.handle_right):
                                a.y *= k * 0.97
                continue
            dx = (bx0 - x0) if x0 < bx0 else (bx1 - x1) if x1 > bx1 else 0.0
            dy = (by0 - y0) if y0 < by0 else (by1 - y1) if y1 > by1 else 0.0
            if not dx and not dy:
                break
            _move_label(sc, cam, o, dx, dy)
    sc.frame_set(sc.frame_start)


def _overlap(a, b):
    ix = min(a[2], b[2]) - max(a[0], b[0])
    iy = min(a[3], b[3]) - max(a[1], b[1])
    if ix <= 0 or iy <= 0:
        return 0.0
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / max(small, 1e-9)


def _separate_labels(sc):
    """Two labels on screen at the same time must never sit on top of each other. The newer one moves
    above or below the older one; if there's no room, the older one goes away when the newer one appears."""
    if _cam is None:
        return
    cam = _cam
    labs = [o for o in _labels if not o.get("kit_bg")]
    if len(labs) < 2:
        return
    done = set()
    gap = 0.03
    for t in _main_times(14):
        f = min(sc.frame_end, frames(t))
        sc.frame_set(f)
        bpy.context.view_layer.update()
        boxes = {o.name: _label_box(sc, cam, o) for o in labs if _shown(o)}
        for i, a in enumerate(labs):
            for b in labs[i + 1:]:
                ba, bb = boxes.get(a.name), boxes.get(b.name)
                if not ba or not bb or (a.name, b.name) in done or _overlap(ba, bb) < 0.05:
                    continue
                done.add((a.name, b.name))
                below = ba[1] - gap - bb[3]                  # move b's top under a's bottom
                above = ba[3] + gap - bb[1]                  # move b's bottom over a's top
                if bb[1] + below >= SAFE_Y[0] + 0.01:
                    _move_label(sc, cam, b, 0.0, below)
                elif bb[3] + above <= SAFE_Y[1] - 0.01:
                    _move_label(sc, cam, b, 0.0, above)
                else:                                        # no room: older label leaves as newer arrives
                    a.hide_render = False
                    a.keyframe_insert("hide_render", frame=max(sc.frame_start, f - 1))
                    a.hide_render = True
                    a.keyframe_insert("hide_render", frame=f)
                    a.hide_render = False
                bpy.context.view_layer.update()
                boxes[b.name] = _label_box(sc, cam, b)
    sc.frame_set(sc.frame_start)


def _hide_cut_off_labels(sc):
    """In the extra camera angles, a label that would be even partly cut off or sit under the title or the
    app's buttons is hidden for that shot instead."""
    if len(_shots) < 2:
        return
    for o in _labels:
        if o.get("kit_bg"):
            continue
        inside = []
        for j, (cam, t0, t1) in enumerate(_shots):
            if j == 0:
                inside.append(True)
                continue
            ok = True
            for t in [t0 + 0.05 + (t1 - t0 - 0.1) * q / 4 for q in range(5)]:
                sc.frame_set(min(sc.frame_end, frames(t)))
                bpy.context.view_layer.update()
                if not _shown(o):
                    continue
                box = _label_box(sc, cam, o)
                if (box is None or box[0] < SAFE_X[0] or box[2] > SAFE_X[1] or box[1] < SAFE_Y[0]
                        or box[3] > SAFE_Y[1]):
                    ok = False
                    break
            inside.append(ok)
        if all(inside) or o.hide_render:
            continue
        for j, (_, t0, _) in enumerate(_shots):
            o.hide_render = not inside[j]
            o.keyframe_insert("hide_render", frame=sc.frame_start if j == 0 else frames(t0))
        o.hide_render = False
    sc.frame_set(sc.frame_start)


def render_frames(out_dir):
    sc = bpy.context.scene
    sc.render.filepath = str(out_dir).rstrip("/") + "/f_"
    bpy.ops.render.render(animation=True)

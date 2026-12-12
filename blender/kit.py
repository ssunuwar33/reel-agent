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
import random

import bpy
from mathutils import Euler, Matrix, Vector

FPS = 15
DURATION = 4.0
ASSETS = {"hdri": None, "textures": {}, "models": {}, "photos": {}}
_budget = {"particles": 0, "copies": 0}
MAX_PARTICLES, MAX_COPIES = 260, 700
_cam = None
_labels = []
_physics = False
_rng = random.Random(1)


# ── setup ────────────────────────────────────────────────────────────────────
def init(duration=4.0, fps=15, res=(540, 960), samples=6, seed=1, assets=None, bloom=True):
    global FPS, DURATION, ASSETS, _cam, _labels, _physics, _rng
    FPS, DURATION = int(fps), float(duration)
    ASSETS = {"hdri": None, "textures": {}, "models": {}, "photos": {}, **(assets or {})}
    _cam, _labels, _physics, _rng = None, [], False, random.Random(seed)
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
}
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
        bg.inputs["Color"].default_value = (*_rgb("#d9dde3" if kind == "studio" else "#efe6da"), 1)
        bg.inputs["Strength"].default_value = 0.35 * strength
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
        _assign(o, mat("#e9ecef", rough=0.8))
        bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 15, 10 + z), rotation=(math.radians(90), 0, 0))
        wall = bpy.context.object
        wall.scale = (40, 20, 1)
        _assign(wall, mat("#e9ecef", rough=0.8))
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
    """Imports a real 3D model fetched from Poly Haven for this scene (see the scene's "assets").
    size = its largest side in metres. Returns a handle, or None if it wasn't available."""
    path = ASSETS.get("models", {}).get(name)
    if not path:
        return None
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
    new = [o for o in bpy.data.objects if o not in before and o.parent is None]
    g = group(name, *new)
    bpy.context.view_layer.update()
    lo, hi = _bounds([o for o in bpy.data.objects if o not in before])
    big = max(hi - lo) or 1
    for o in new:
        o.location -= Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    g.scale = (size / big,) * 3
    g.location = loc
    g.rotation_euler = Euler([math.radians(a) for a in rot])
    return g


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
    for i in range(max(2, min(int(layers), 10))):
        z = height * (i + 0.5) / layers
        o = plane((size, size), loc=(0, 0, z), m=mat(color, rough=1.0, alpha=max(0.02, density / layers * 1.4)))
        o["kit_bg"] = True
        out.append(o)
    return out


# ── storytelling ─────────────────────────────────────────────────────────────
def _limb(parent_pos, length, radius, m, name):
    pivot = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(pivot)
    pivot.location = parent_pos
    seg = cyl(r=radius, h=length, loc=(0, 0, -length / 2), m=m, verts=16)
    seg.parent = pivot
    return pivot, seg


def person(loc=(0, 0, 0), pose="stand", color="#3a86ff", skin="#d9a07a", rot=0.0, scale=1.0, pants="#1d3557",
           t0=0.0):
    """A simple 1.75 m person facing -Y (towards a front camera). pose: stand | point | wave | cheer | think |
    type (seated at a desk, hands moving) | walk (legs and arms swing; move it with move()/follow()) | sit.
    rot = turn in degrees. Returns a handle (group) you can move/rotate."""
    shirt, legs_m, skin_m = mat("fabric", color=color), mat("fabric", color=pants), mat("skin", color=skin)
    seated = pose in ("type", "sit")
    hip_z = 0.55 if seated else 0.95
    parts = []
    torso = sphere(r=0.21, loc=(0, 0, hip_z + 0.32), scale=(1, 0.65, 1.55), m=shirt)
    head = sphere(r=0.125, loc=(0, 0, hip_z + 0.74), m=skin_m)
    parts += [torso, head]
    legs, arms = [], []
    for sx in (-1, 1):
        lp, ls = _limb((0.1 * sx, 0, hip_z), 0.9 if not seated else 0.5, 0.075, legs_m, "leg")
        ap, as_ = _limb((0.27 * sx, 0, hip_z + 0.55), 0.62, 0.055, shirt, "arm")
        legs.append(lp)
        arms.append(ap)
        parts += [lp, ls, ap, as_]
        ap.rotation_euler.y = math.radians(8 * sx)
    R, L = arms[1], arms[0]          # right arm is +X
    if seated:
        for lp in legs:
            lp.rotation_euler.x = math.radians(-90)
    if pose == "point":
        R.rotation_euler = Euler((math.radians(-85), 0, math.radians(-10)))
    elif pose in ("wave", "cheer"):
        R.rotation_euler.y = math.radians(-150)
        if pose == "cheer":
            L.rotation_euler.y = math.radians(150)
        t = 0.0
        while t <= DURATION:
            R.rotation_euler.y = math.radians(-150 + (12 if int(t / 0.25) % 2 else -12))
            R.keyframe_insert("rotation_euler", frame=frames(t))
            t += 0.25
    elif pose == "think":
        R.rotation_euler = Euler((math.radians(-150), 0, math.radians(25)))
    elif pose == "type":
        for a in arms:
            a.rotation_euler.x = math.radians(-65)
        t = 0.0
        while t <= DURATION:
            for i, a in enumerate(arms):
                a.rotation_euler.x = math.radians(-65 + (6 if (int(t / 0.15) + i) % 2 else -2))
                a.keyframe_insert("rotation_euler", frame=frames(t))
            t += 0.15
    elif pose == "walk":
        t = 0.0
        while t <= DURATION:
            ph = math.sin(t / 0.9 * 2 * math.pi)
            for i, (lp, ap) in enumerate(zip(legs, arms)):
                sgn = 1 if i else -1
                lp.rotation_euler.x = math.radians(25 * ph * sgn)
                ap.rotation_euler.x = math.radians(-22 * ph * sgn)
                lp.keyframe_insert("rotation_euler", frame=frames(t))
                ap.keyframe_insert("rotation_euler", frame=frames(t))
            t += 0.15
    g = group("person", torso, head, legs, arms)
    g.location = _vec3(loc)
    g.rotation_euler.z = math.radians(float(rot) if isinstance(rot, (int, float)) else _vec3(rot)[2])
    g.scale = (scale,) * 3
    return g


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


def camera(target=(0, 0, 1), distance="auto", height=0.18, move="orbit", angle=-60.0, sweep=35.0,
           lens=30, subject=None):
    """Adds the camera and its move. target = what it looks at; distance "auto" frames everything (or
    `subject`, a list of objects). height = 0 (eye level) … 1 (overhead). move: orbit | dolly_in |
    dolly_out | pan_left | pan_right | crane_up | crane_down | static | push_orbit.
    angle = where the camera starts around the subject (degrees, -90 = front)."""
    global _cam
    sc = bpy.context.scene
    cd = bpy.data.cameras.new("Cam")
    cd.lens, cd.sensor_fit = lens, "VERTICAL"
    cd.shift_y = -0.1            # keep the subject above the captions
    cd.clip_end = 2000
    _cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(_cam)
    sc.camera = _cam
    bpy.context.view_layer.update()
    objs = subject or [o for o in sc.objects if o.type in ("MESH", "CURVE", "FONT") and o.dimensions.length < 150
                       and not o.hide_render and not o.get("kit_bg") and o.location.length < 60]
    lo, hi = _bounds(objs)
    centre = Vector(target) if target is not None else (lo + hi) / 2
    radius = max(0.5, (hi - lo).length / 2)
    if distance == "auto":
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
    for t, az, dist, e in plan:
        key(_cam, t, loc=tuple(pos(az, dist, e)))
    return _cam


# ── finish & render (called by the runner) ───────────────────────────────────
def finish():
    sc = bpy.context.scene
    if _cam is None:
        camera()
    for o in _labels:
        c = o.constraints.new("TRACK_TO")
        c.target, c.track_axis, c.up_axis = _cam, "TRACK_Z", "UP_Y"
    _fit_labels(sc)
    if _physics and sc.rigidbody_world is not None:
        try:
            bpy.ops.ptcache.bake_all(bake=True)
        except Exception:
            pass
    sc.frame_end = max(2, round(DURATION * FPS))


def _fit_labels(sc):
    """Shrinks any label wider than ~75% of the view (checked at the closest camera moment)."""
    if not _labels or _cam is None:
        return
    cd = _cam.data
    aspect = sc.render.resolution_x / sc.render.resolution_y
    half_w = math.tan(math.atan(cd.sensor_height / 2 / cd.lens)) * aspect
    for o in _labels:
        if o.get("kit_bg"):
            continue
        widest = 0.0
        for f in (sc.frame_start, (sc.frame_start + sc.frame_end) // 2, sc.frame_end):
            sc.frame_set(f)
            dist = max(0.1, (_cam.matrix_world.translation - o.matrix_world.translation).length)
            widest = max(widest, o.dimensions.x / (2 * dist * half_w))
        if widest > 0.75:
            k = 0.75 / widest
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


def render_frames(out_dir):
    sc = bpy.context.scene
    sc.render.filepath = str(out_dir).rstrip("/") + "/f_"
    bpy.ops.render.render(animation=True)

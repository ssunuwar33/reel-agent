"""Real-looking people for kit.person(): MakeHuman / MPFB characters (CC0) with skin, eyes, hair and clothes,
posed with their skeleton. Needs the MPFB extension + the MakeHuman system assets (installed by
`python -m agent.humans setup`); without them `available()` is False and kit.person() draws nothing."""
import math
import re
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

PKG = "bl_ext.user_default.mpfb"
_svc = {}


def _services():
    if "H" in _svc or _svc.get("failed"):
        return None if _svc.get("failed") else _svc
    try:
        import addon_utils
        addon_utils.enable(PKG, default_set=True)
        m = lambda n: sys.modules[f"{PKG}.{n}"]               # noqa: E731
        _svc.update(H=m("services.humanservice").HumanService, T=m("services.targetservice").TargetService,
                    A=m("services.assetservice").AssetService,
                    P=m("entities.objectproperties").HumanObjectProperties)
        return _svc
    except Exception as e:                                       # not installed → no people
        print(f"PEOPLE: MPFB not available ({type(e).__name__}: {str(e)[:120]})", file=sys.stderr)
        _svc["failed"] = True
        return None


def _assets(sub, ext="mhclo"):
    s = _services()
    if not s:
        return []
    try:
        lst = s["A"].list_mhclo_assets(sub) if ext == "mhclo" else s["A"].list_mhmat_assets(sub)
        return [Path(p) for p in lst]
    except Exception:
        return []


def available(require_clothes=True) -> bool:
    """People are only drawn when they can be dressed (never a bare body)."""
    if not _services():
        return False
    import os
    return bool(_assets("clothes")) or not require_clothes or os.environ.get("PEOPLE_TEST_BARE") == "1"


def _pick(paths, patterns, avoid=()):
    for pat in patterns:
        for p in sorted(paths):
            st = p.stem.lower()
            if re.search(pat, st) and not any(re.search(a, st) for a in avoid):
                return p
    return None


def _age_value(years):
    """MakeHuman age macro: 0 = 1 yr, 0.1875 = 11, 0.5 = 25, 1 = 90."""
    y = float(years)
    if y <= 11:
        return max(0.0, (y - 1) / 10 * 0.1875)
    if y <= 25:
        return 0.1875 + (y - 11) / 14 * 0.3125
    return min(1.0, 0.5 + (y - 25) / 65 * 0.5)


SKIN_WORD = {"light": "caucasian", "medium": "asian", "dark": "african", "brown": "african", "tan": "asian",
             "white": "caucasian", "black": "african", "asian": "asian", "african": "african", "caucasian": "caucasian"}
OUTFITS = {"casual": r"casual", "work": r"work", "suit": r"elegant|suit", "sport": r"sport", "formal": r"elegant"}


def _skin_and_mix(skin, male, years):
    tone = SKIN_WORD.get(str(skin).lower(), "caucasian")
    age = "young" if years < 35 else ("middleage" if years < 60 else "old")
    sex = "male" if male else "female"
    mix = {"african": 0.15, "asian": 0.15, "caucasian": 0.15}
    mix[tone] = 0.7
    return f"{age}_{tone}_{sex}", mix


def make(gender="female", age=30, build="average", skin="light", outfit="casual", hair=True, seed=0):
    """→ (armature, [meshes]) of one dressed person standing at the origin, facing -Y, feet on z=0."""
    s = _services()
    H, T, P = s["H"], s["T"], s["P"]
    male = str(gender).lower().startswith(("m", "boy", "man"))
    years = float(age) if isinstance(age, (int, float)) else {"child": 9, "kid": 9, "teen": 15, "young": 25,
                                                             "adult": 32, "middle": 48, "old": 72}.get(str(age), 30)
    before = set(bpy.data.objects)
    body = H.create_human()
    name_skin, mix = _skin_and_mix(skin, male, years)
    vals = {"gender": 1.0 if male else 0.0, "age": _age_value(years),
            "muscle": {"slim": 0.45, "athletic": 0.7, "strong": 0.75, "heavy": 0.5}.get(build, 0.5),
            "weight": {"slim": 0.35, "athletic": 0.5, "strong": 0.6, "heavy": 0.8}.get(build, 0.5),
            "height": 0.55 if male else 0.45, **mix}
    for k, v in vals.items():
        P.set_value(k, v, entity_reference=body)
    T.reapply_macro_details(body)
    rig = H.add_builtin_rig(body, "default")
    for sub, pats in (("eyes", [r"high-poly", r"low-poly"]), ("eyebrows", [r"eyebrow0?0?1", r"."]),
                      ("eyelashes", [r"eyelashes0?1", r"."])):
        p = _pick(_assets(sub), pats)
        if p:
            try:
                H.add_mhclo_asset(str(p), body, asset_type={"eyes": "Eyes", "eyebrows": "Eyebrows",
                                                            "eyelashes": "Eyelashes"}[sub], subdiv_levels=0)
            except Exception as e:
                print(f"PEOPLE: {sub} skipped ({str(e)[:80]})", file=sys.stderr)
    sex = "male" if male else "female"
    cl = _assets("clothes")
    style = OUTFITS.get(str(outfit).lower(), r"casual")
    suit = _pick(cl, [rf"^{sex}_.*({style})", rf"^{sex}_.*casual", rf"^{sex}_"])
    shoes = _pick(cl, [r"shoes0?[1-6]"]) if suit and "shoe" not in suit.stem.lower() else None
    if hair and years > 2:
        hp = _pick(_assets("hair"), [r"short0?2", r"short0?4", r"short"] if male else
                   [r"ponytail", r"bob0?1", r"long0?1", r"bob"])
        if hp:
            cl_add = [(hp, "Hair")]
        else:
            cl_add = []
    else:
        cl_add = []
    for p, kind in ([(suit, "Clothes"), (shoes, "Clothes")] if suit else []) + cl_add:
        if p:
            try:
                H.add_mhclo_asset(str(p), body, asset_type=kind, subdiv_levels=0)
            except Exception as e:
                print(f"PEOPLE: {p.stem} skipped ({str(e)[:80]})", file=sys.stderr)
    try:
        mh = s["A"].find_asset_absolute_path(name_skin + ".mhmat", asset_subdir="skins") or \
            s["A"].find_asset_absolute_path("default.mhmat", asset_subdir="skins")
        if mh:
            H.set_character_skin(mh, body, skin_type="MAKESKIN")
    except Exception as e:
        print(f"PEOPLE: skin skipped ({str(e)[:80]})", file=sys.stderr)
    sub = body.modifiers.new("smooth", "SUBSURF")              # smooth skin on screen, cheap in the viewport
    sub.levels, sub.render_levels = 0, 1
    meshes = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    for o in meshes:
        if o is not body and o.parent is None:
            o.parent = rig
    return rig, meshes


# ── posing ──────────────────────────────────────────────────────────────────
def _aim(rig, bone, direction, amount=1.0):
    """Turns a bone (in the armature's own space) so it points along `direction`."""
    pb = rig.pose.bones.get(bone)
    if pb is None:
        return
    bpy.context.view_layer.update()
    cur = (pb.tail - pb.head).normalized()
    want = Vector(direction).normalized()
    axis, ang = cur.rotation_difference(want).to_axis_angle()
    q = Matrix.Rotation(ang * amount, 4, axis).to_quaternion()
    m =Matrix.Translation(pb.head) @ q.to_matrix().to_4x4() @ Matrix.Translation(-pb.head) @ pb.matrix
    pb.matrix = m
    bpy.context.view_layer.update()


def _bend(rig, bone, axis, deg):
    """Rotates a bone about an armature-space axis through its own head."""
    pb = rig.pose.bones.get(bone)
    if pb is None:
        return
    bpy.context.view_layer.update()
    r = Matrix.Rotation(math.radians(deg), 4, Vector(axis))
    pb.matrix = Matrix.Translation(pb.head) @ r @ Matrix.Translation(-pb.head) @ pb.matrix
    bpy.context.view_layer.update()


BODY = ["root", "spine05", "spine04", "spine03", "spine02", "spine01", "neck01", "neck02", "neck03", "head",
        "clavicle.L", "clavicle.R", "shoulder01.L", "shoulder01.R", "upperarm01.L", "upperarm01.R",
        "upperarm02.L", "upperarm02.R", "lowerarm01.L", "lowerarm01.R", "lowerarm02.L", "lowerarm02.R",
        "wrist.L", "wrist.R", "pelvis.L", "pelvis.R", "upperleg01.L", "upperleg01.R", "upperleg02.L",
        "upperleg02.R", "lowerleg01.L", "lowerleg01.R", "lowerleg02.L", "lowerleg02.R", "foot.L", "foot.R"]


def reset(rig):
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
    bpy.context.view_layer.update()


def key_all(rig, frame):
    for n in BODY:
        pb = rig.pose.bones.get(n)
        if pb is not None:
            pb.keyframe_insert("rotation_quaternion", frame=frame)
            if n == "root":
                pb.keyframe_insert("location", frame=frame)


def _arm(rig, side, upper, lower, hand=None):
    s = "L" if side == "L" else "R"
    _aim(rig, f"upperarm01.{s}", upper)
    _aim(rig, f"lowerarm01.{s}", lower)
    if hand is not None:
        _aim(rig, f"wrist.{s}", hand)


def _leg(rig, side, upper, lower, foot=None):
    _aim(rig, f"upperleg01.{side}", upper)
    _aim(rig, f"lowerleg01.{side}", lower)
    if foot is not None:
        _aim(rig, f"foot.{side}", foot)


def _look(rig, up=0.0, turn=0.0):
    """Head and neck: up = degrees to look up (negative = down), turn = degrees to the person's left."""
    for b, share in (("neck01", 0.3), ("neck02", 0.3), ("head", 0.4)):
        if up:
            _bend(rig, b, (1, 0, 0), -up * share)           # -X axis: tilts the face (facing -Y) upwards
        if turn:
            _bend(rig, b, (0, 0, 1), -turn * share)


def pose(rig, name, phase=0.0, look_up=0.0, look_turn=0.0, point=None):
    """Sets one pose (armature space; the person faces -Y, their left is +X).
    phase 0-1 animates cyclic poses (walk, wave, talk)."""
    reset(rig)
    sw = math.sin(phase * 2 * math.pi)
    if name in ("stand", "look_up", "idle", "talk"):
        _arm(rig, "L", (0.18, 0.02, -1), (0.12, -0.12, -1))
        _arm(rig, "R", (-0.18, 0.02, -1), (-0.12, -0.12, -1))
        if name == "talk":
            _arm(rig, "R", (-0.25, -0.15, -1), (-0.1 - 0.15 * sw, -1, 0.2 + 0.1 * sw))
        if name == "look_up":
            look_up = look_up or 40
    elif name == "point":
        d = Vector(point or (-0.6, -1, 0.15)).normalized()
        if d.x > 0.15:                                   # target on their left → the left arm points
            _arm(rig, "L", d, d)
            _arm(rig, "R", (-0.18, 0.02, -1), (-0.12, -0.12, -1))
        else:
            _arm(rig, "R", d, d)
            _arm(rig, "L", (0.18, 0.02, -1), (0.12, -0.12, -1))
    elif name == "wave":
        _arm(rig, "R", (-0.9, -0.1, 0.45), (-0.25 + 0.35 * sw, -0.15, 1))
        _arm(rig, "L", (0.18, 0.02, -1), (0.12, -0.12, -1))
    elif name == "cheer":
        _arm(rig, "R", (-0.45, 0, 1), (-0.25, 0, 1))
        _arm(rig, "L", (0.45, 0, 1), (0.25, 0, 1))
    elif name in ("hold", "hold_one"):
        _arm(rig, "R", (-0.12, -0.25, -1), (-0.05, -1, 0.05))
        if name == "hold":
            _arm(rig, "L", (0.12, -0.25, -1), (0.05, -1, 0.05))
        else:
            _arm(rig, "L", (0.18, 0.02, -1), (0.12, -0.12, -1))
    elif name == "think":
        _arm(rig, "R", (-0.15, -0.35, -1), (0.25, -0.35, 1))
        _arm(rig, "L", (0.15, -0.3, -1), (-0.6, -1, 0.1))
        look_up = look_up or 8
    elif name == "shrug":
        _arm(rig, "R", (-0.35, -0.1, -1), (-0.8, -0.6, 0.1))
        _arm(rig, "L", (0.35, -0.1, -1), (0.8, -0.6, 0.1))
    elif name == "walk":
        a = 0.45 * sw
        _leg(rig, "L", (0, -a, -1), (0, -a + 0.35 * max(0, sw), -1))
        _leg(rig, "R", (0, a, -1), (0, a + 0.35 * max(0, -sw), -1))
        _arm(rig, "L", (0.15, 0.4 * sw, -1), (0.1, 0.4 * sw - 0.3, -1))
        _arm(rig, "R", (-0.15, -0.4 * sw, -1), (-0.1, -0.4 * sw - 0.3, -1))
    elif name in ("sit", "type"):
        _leg(rig, "L", (0.05, -1, -0.05), (0.03, -0.1, -1))
        _leg(rig, "R", (-0.05, -1, -0.05), (-0.03, -0.1, -1))
        if name == "type":
            _arm(rig, "L", (0.12, -0.3, -1), (0.06, -1, -0.05 + 0.05 * sw))
            _arm(rig, "R", (-0.12, -0.3, -1), (-0.06, -1, -0.05 - 0.05 * sw))
        else:
            _arm(rig, "L", (0.12, -0.3, -1), (0.08, -1, -0.25))
            _arm(rig, "R", (-0.12, -0.3, -1), (-0.08, -1, -0.25))
    elif name == "crouch":
        _leg(rig, "L", (0.15, -1, -0.6), (0.1, 0.3, -1))
        _leg(rig, "R", (-0.15, -1, -0.6), (-0.1, 0.3, -1))
        _arm(rig, "L", (0.2, -0.6, -1), (0.1, -1, -0.4))
        _arm(rig, "R", (-0.2, -0.6, -1), (-0.1, -1, -0.4))
    else:
        _arm(rig, "L", (0.18, 0.02, -1), (0.12, -0.12, -1))
        _arm(rig, "R", (-0.18, 0.02, -1), (-0.12, -0.12, -1))
    if look_up or look_turn:
        _look(rig, look_up, look_turn)


def hand_anchor(rig, side="R"):
    """An empty fixed to the palm, to put a held object in (parent it) or to aim a close-up at."""
    e = bpy.data.objects.new(f"hand.{side}", None)
    bpy.context.scene.collection.objects.link(e)
    bone = rig.pose.bones.get(f"wrist.{side}") or rig.pose.bones.get(f"lowerarm02.{side}")
    e.parent = rig
    e.parent_type = "BONE"
    e.parent_bone = bone.name
    e.location = (0, bone.length * 1.4, 0)                  # bone tail is at y = length in bone space
    return e

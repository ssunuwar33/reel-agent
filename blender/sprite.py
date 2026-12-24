"""Renders ONE real object (a downloaded 3D model, or a MakeHuman person in a pose) on a see-through background
from several angles, studio-lit and auto-framed — the "object pictures" the 2.5D scenes animate.

    python blender/sprite.py job.json      job = {"path", "out", "angles": [-30, 15, …], "size": 768,
                                                  "samples": 24, "kind": "model"|"person", "person": {...}}
Prints SPRITE_OK <json meta> at the end.
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import bpy                      # noqa: E402
import kit                      # noqa: E402
from mathutils import Vector    # noqa: E402

job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out = Path(job["out"])
out.mkdir(parents=True, exist_ok=True)
size = int(job.get("size", 768))
kit.init(duration=1, fps=12, res=(size, size), samples=int(job.get("samples", 24)), seed=1, bloom=False,
         assets={"models": {"obj": job.get("path", "")}, "model_faces": 200000,
                 "hdri_studio": job.get("hdri_studio") or None, "textures": {}})
sc = bpy.context.scene
sc.render.film_transparent = True
sc.render.image_settings.file_format = "PNG"
sc.render.image_settings.color_mode = "RGBA"
kit.sky("studio")                                    # soft studio light (and a real studio photo if fetched)
if job.get("kind") == "person":
    p = job.get("person") or {}
    obj = kit.person(loc=(0, 0, 0), pose=p.get("pose", "stand"), gender=p.get("gender", "female"),
                     age=p.get("age", 30), skin=p.get("skin", "light"), outfit=p.get("outfit", "casual"))
else:
    obj = kit.model("obj", loc=(0, 0, 0), size=float(job.get("size_m", 1.0)))
if obj is None:
    print("SPRITE_ERROR no object")
    sys.exit(1)
bpy.context.view_layer.update()
meshes = [o for o in sc.objects if o.type == "MESH" and not o.hide_render and not o.get("kit_bg")]
if not meshes:
    print("SPRITE_ERROR nothing visible")
    sys.exit(1)
lo, hi = kit._shape_bounds(meshes)
centre = (lo + hi) / 2
radius = max(0.02, (hi - lo).length / 2)
for o in [o for o in sc.objects if o.type == "MESH" and o.get("kit_bg")]:
    o.hide_render = True                             # no floor or backdrop: only the object

cam_d = bpy.data.cameras.new("cam")
cam_d.lens = 70
cam_d.clip_start = radius * 0.01
cam_d.clip_end = radius * 100
cam = bpy.data.objects.new("cam", cam_d)
sc.collection.objects.link(cam)
sc.camera = cam
fov = 2 * math.atan(36 / 2 / cam_d.lens)
dist = radius / math.sin(fov / 2) * 1.08
elev = math.radians(float(job.get("elevation", 18)))

# three soft studio lights that turn with the camera (key, fill, rim), sized to the object
lights = []
for name, daz, el, power, sz in (("key", 40, 40, 1.0, 1.4), ("fill", -60, 15, 0.45, 2.0), ("rim", 170, 50, 0.8, 1.0)):
    L = bpy.data.lights.new(name, "AREA")
    L.shape, L.size = "DISK", radius * sz * 1.5
    o = bpy.data.objects.new(name, L)
    sc.collection.objects.link(o)
    lights.append((o, daz, el, power))

meta = {"angles": [], "files": {}, "aspect": 1.0, "ground": 1.0}
for yaw in job.get("angles", [-30]):
    a = math.radians(-90 + float(yaw))               # yaw 0 = front (camera on -Y), positive = turns to show the right
    pos = centre + Vector((math.cos(a) * math.cos(elev), math.sin(a) * math.cos(elev), math.sin(elev))) * dist
    cam.location = pos
    cam.rotation_euler = (centre - pos).to_track_quat("-Z", "Y").to_euler()
    for o, daz, el, power in lights:
        aa, ee = a + math.radians(daz), math.radians(el)
        o.location = centre + Vector((math.cos(aa) * math.cos(ee), math.sin(aa) * math.cos(ee), math.sin(ee))) * dist * 0.8
        o.rotation_euler = (centre - o.location).to_track_quat("-Z", "Y").to_euler()
        o.data.energy = 30.0 * power * (dist * 0.8) ** 2
    f = out / f"yaw_{int(round(float(yaw))):+04d}.png"
    sc.render.filepath = str(f)
    bpy.ops.render.render(write_still=True)
    meta["angles"].append(float(yaw))
    meta["files"][str(float(yaw))] = f.name
print("SPRITE_OK " + json.dumps(meta))

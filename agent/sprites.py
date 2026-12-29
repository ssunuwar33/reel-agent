"""Real pictures for the 2.5D scenes.

1. Object pictures from REAL 3D models: each found model (BlenderKit, Poly Haven, Sketchfab, NASA — no credit
   needed) is rendered alone in Blender, studio-lit, on a see-through background, from several angles.
   People are MakeHuman humans rendered in a few poses.
2. Photo cut-outs (fallback when no model exists): free Pexels photos, Claude picks the right one, the
   background is removed with rembg (MIT).
3. Real photo backgrounds that move in 3D: a Pexels photo of the place + its depth from Depth Anything V2 Small
   (Apache-2.0); the page moves every pixel by its depth, so the camera can pan and push through the photo.

Everything lands in <workdir>/pics/ and is described for the 2D director by `for_director()`.
"""
import io
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from .config import CFG, ROOT, log

S = (CFG.get("video", {}).get("2d", {}) or {}).get("pictures", {}) or {}
ANGLES = [float(a) for a in S.get("angles", [-40, -20, 0, 20, 40, 60, 90, 135])]
POSES = S.get("poses", ["stand", "point", "look_up", "hold_one", "think", "walk"])
PEXELS = "https://api.pexels.com/v1"
CACHE = Path(os.environ.get("REEL_ASSET_CACHE", Path.home() / ".cache" / "reel-agent-assets")) / "pics"
DEPTH_URL = "https://github.com/fabio-sim/Depth-Anything-ONNX/releases/download/v2.0.0/depth_anything_v2_vits.onnx"


def _crop(png: Path) -> tuple[float, int]:
    """Trims the see-through margin; → (aspect w/h, height px)."""
    from PIL import Image
    im = Image.open(png).convert("RGBA")
    box = im.getchannel("A").point(lambda v: 255 if v > 10 else 0).getbbox()
    if box:
        pad = 6
        box = (max(0, box[0] - pad), max(0, box[1] - pad), min(im.width, box[2] + pad), min(im.height, box[3] + pad))
        im = im.crop(box)
    im.save(png)
    return round(im.width / max(1, im.height), 4), im.height


def _blender_job(job: dict, tmp: Path, timeout: int = 900) -> dict | None:
    f = tmp / f"_sprite_{abs(hash(job['out'])) % 10**8}.json"
    f.write_text(json.dumps(job), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "YT_", "FB_", "IG_",
                                                                      "GH_", "GITHUB_TOKEN", "PEXELS", "GEMINI"))}
    try:
        r = subprocess.run([sys.executable, str(ROOT / "blender" / "sprite.py"), str(f)], capture_output=True, text=True,
                           timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return None
    finally:
        f.unlink(missing_ok=True)
    m = re.search(r"SPRITE_OK (\{.*\})", r.stdout or "")
    if not m:
        log(f"Object picture failed: {((r.stderr or r.stdout) or '')[-300:]}")
        return None
    return json.loads(m.group(1))


def render_model(key: str, m: dict, pics: Path, tmp: Path) -> dict | None:
    out = pics / key
    meta = _blender_job({"path": m["path"], "out": str(out), "angles": ANGLES, "size": int(S.get("size", 720)),
                         "samples": int(S.get("samples", 24)), "size_m": 1.0, "kind": "model"}, tmp)
    if not meta:
        return None
    return _finish(key, out, meta, kind="model", source=m.get("name", ""), real_m=float(m.get("size_m") or 0.3),
                   looks=m.get("looks_like", ""))


def render_person(key: str, it: dict, pics: Path, tmp: Path) -> dict | None:
    out = pics / key
    files, aspect = {}, {}
    look = f"{it.get('looks_like', '')} {it.get('key', '')}".lower()
    gender = "male" if re.search(r"\b(man|men|boy|male|father|dad|guy|he)\b", look) else "female"
    for pose in POSES:
        meta = _blender_job({"kind": "person", "out": str(out / pose), "angles": [-20], "size": int(S.get("size", 720)),
                             "samples": int(S.get("samples", 24)), "person": {"pose": pose, "gender": gender,
                                                                                "age": 32, "skin": "medium"}}, tmp)
        if not meta:
            continue
        f = out / pose / list(meta["files"].values())[0]
        aspect[pose], _ = _crop(f)
        files[pose] = str(f)
    if not files:
        return None
    return {"key": key, "kind": "person", "poses": files, "aspect": aspect, "real_m": 1.72,
            "looks": it.get("looks_like", ""), "source": "MakeHuman (CC0)"}


def _finish(key, out, meta, kind, source, real_m, looks) -> dict:
    files, aspect = {}, {}
    for yaw, name in meta["files"].items():
        f = out / name
        aspect[yaw], _ = _crop(f)
        files[yaw] = str(f)
    return {"key": key, "kind": kind, "angles": sorted(float(a) for a in files), "files": files, "aspect": aspect,
            "real_m": real_m, "looks": looks, "source": source}


# ── 2. photo cut-outs ─────────────────────────────────────────────────────────
def _pexels(query: str, orientation: str | None = None, n: int = 10) -> list[dict]:
    key = os.environ.get("PEXELS_API_KEY", "")
    if not key:
        return []
    params = {"query": query, "per_page": n}
    if orientation:
        params["orientation"] = orientation
    try:
        r = requests.get(f"{PEXELS}/search", params=params, headers={"Authorization": key}, timeout=20)
        r.raise_for_status()
        return [{"id": p["id"], "thumb": p["src"]["medium"], "url": p["src"]["large2x"], "alt": p.get("alt", ""),
                 "by": p.get("photographer", "")} for p in r.json().get("photos", [])]
    except (requests.RequestException, ValueError, KeyError) as e:
        log(f"Pexels search '{query}' failed: {str(e)[:120]}")
        return []


def _pick(what: str, cands: list[dict], tmp: Path, purpose: str) -> dict | None:
    """Claude looks at a numbered grid of photos and picks the one that clearly shows `what`."""
    from PIL import Image, ImageDraw
    from .llm import ask_json, set_step
    tiles = []
    for c in cands[:9]:
        try:
            im = Image.open(io.BytesIO(requests.get(c["thumb"], timeout=20).content)).convert("RGB")
            im.thumbnail((300, 300))
            tiles.append((c, im))
        except Exception:
            continue
    if not tiles:
        return None
    grid = Image.new("RGB", (3 * 310, ((len(tiles) + 2) // 3) * 340), "white")
    d = ImageDraw.Draw(grid)
    for k, (c, im) in enumerate(tiles):
        x, y = (k % 3) * 310, (k // 3) * 340
        grid.paste(im, (x + 5, y + 35))
        d.text((x + 8, y + 6), str(k + 1), fill=(220, 0, 0))
    g = tmp / f"pick_{abs(hash(what)) % 10**6}.jpg"
    grid.save(g, quality=85)
    set_step("models-pick")
    out = ask_json("You pick photos for an explainer reel. Be strict: the photo must clearly show exactly the thing.",
                   f"Which numbered photo best works as {purpose} for: \"{what}\"? It must clearly show exactly that "
                   f"(not a similar thing), sharp, well lit, no text or watermark, no recognisable brand logo, no people "
                   f"unless asked. Answer 0 if none fits.\nOUTPUT JSON ONLY: {{\"choice\": 3}}", images=[str(g)],
                   max_tokens=300)
    try:
        k = int(out.get("choice", 0))
    except (TypeError, ValueError):
        return None
    return tiles[k - 1][0] if 1 <= k <= len(tiles) else None


_rem = {}
CUT_MODEL = S.get("cut_model", "isnet-general-use")    # Apache-2.0 (rembg's own default model is non-commercial)


def _cut(raw: bytes) -> bytes:
    from rembg import new_session, remove
    if "s" not in _rem:
        _rem["s"] = new_session(CUT_MODEL)
    return remove(raw, session=_rem["s"], post_process_mask=True)


def cutout(key: str, it: dict, pics: Path, tmp: Path) -> dict | None:
    q = str(it.get("model_search") or it.get("search") or key.replace("_", " "))
    c = _pick(q, _pexels(q), tmp, "a cut-out object picture (one object, plain background preferred)")
    if not c:
        return None
    try:
        raw = requests.get(c["url"], timeout=60).content
        png = _cut(raw)
    except Exception as e:
        log(f"Cut-out of {key} failed: {str(e)[:150]}")
        return None
    out = pics / key
    out.mkdir(parents=True, exist_ok=True)
    f = out / "photo.png"
    f.write_bytes(png)
    a, _ = _crop(f)
    return {"key": key, "kind": "photo", "angles": [0.0], "files": {"0.0": str(f)}, "aspect": {"0.0": a},
            "real_m": 0.3, "looks": it.get("looks_like", ""), "source": f"Pexels photo by {c['by']}"}


# ── 3. photo backgrounds with depth layers ────────────────────────────────────
_depth = {}


def _depth_map(img):
    """→ float depth 0 (far) … 1 (near), same size as the image (Depth Anything V2 Small, ONNX on the CPU)."""
    import numpy as np
    import onnxruntime as ort
    from PIL import Image
    if "sess" not in _depth:
        mpath = CACHE / "depth_anything_v2_vits.onnx"
        if not mpath.exists():
            mpath.parent.mkdir(parents=True, exist_ok=True)
            mpath.write_bytes(requests.get(DEPTH_URL, timeout=300).content)
        _depth["sess"] = ort.InferenceSession(str(mpath), providers=["CPUExecutionProvider"])
    sess = _depth["sess"]
    x = np.asarray(img.convert("RGB").resize((518, 518)), dtype=np.float32) / 255.0
    x = (x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    d = sess.run(None, {sess.get_inputs()[0].name: x})[0].squeeze()
    d = (d - d.min()) / max(1e-6, d.max() - d.min())
    return np.asarray(Image.fromarray((d * 255).astype("uint8")).resize(img.size, Image.BILINEAR), dtype=np.float32) / 255


def depth_maps(photo: Path, out: Path) -> dict:
    """The photo (cropped to cover the phone screen) + two movement maps made from its depth:
    pan.png moves near things more than far ones sideways, push.png makes near things grow faster on a push-in.
    The scene page moves every pixel by these maps, so the photo moves like real 3D (no cut-out tears)."""
    import numpy as np
    from PIL import Image, ImageFilter, ImageOps
    img = ImageOps.exif_transpose(Image.open(photo)).convert("RGB")
    W, H = 1080, 1920
    s = max(W / img.width, H / img.height) * 1.06            # a little extra so moved edges never show
    img = img.resize((int(img.width * s + 0.5), int(img.height * s + 0.5)), Image.LANCZOS)
    w, h = img.size
    out.mkdir(parents=True, exist_ok=True)
    img.save(out / "photo.jpg", quality=90)
    d = _depth_map(img)
    d = np.asarray(Image.fromarray((d * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(6)), dtype=np.float32) / 255
    mid = np.full_like(d, 128, dtype=np.uint8)
    pan = np.dstack([(d * 255).astype("uint8"), mid, mid])
    Image.fromarray(pan, "RGB").save(out / "pan.png")
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w / 2, h * 0.46
    k = d ** 1.3                                             # near things move most
    px = 128 - k * (xx - cx) / (w / 2) * 127                 # scale > 0 → pixels flow outwards = push-in
    py = 128 - k * (yy - cy) / (h / 2) * 127
    push = np.dstack([np.clip(px, 0, 255).astype("uint8"), np.clip(py, 0, 255).astype("uint8"), mid])
    Image.fromarray(push, "RGB").save(out / "push.png")
    return {"photo": str(out / "photo.jpg"), "pan": str(out / "pan.png"), "push": str(out / "push.png"), "size": [w, h]}


def background(key: str, place: str, pics: Path, tmp: Path) -> dict | None:
    c = _pick(place, _pexels(place, "portrait"), tmp, "a background photo of the place (empty, no people, room to put "
                                                       "objects in the middle)")
    if not c:
        return None
    out = pics / f"bg_{key}"
    out.mkdir(parents=True, exist_ok=True)
    photo = out / "photo.jpg"
    try:
        photo.write_bytes(requests.get(c["url"], timeout=60).content)
        layers = depth_maps(photo, out)
    except Exception as e:
        log(f"Background {key} failed: {str(e)[:150]}")
        return None
    return {"key": key, "kind": "background", "place": place, "layers": layers, "source": f"Pexels photo by {c['by']}"}


# ── all of it ─────────────────────────────────────────────────────────────────
BODY_PART = re.compile(r"\b(hands?|fingers?|ears?|eyes?|arms?|feet|foot|legs?|faces?|heads?|mouths?|noses?|"
                       r"teeth|tooth|skin|lungs?|brain|heart|stomach|palms?|thumbs?|lips?)\b", re.I)


def gather(refs: list[dict], ready: dict, places: list[str], workdir: Path) -> dict:
    """→ {"objects": {key: …}, "backgrounds": {key: …}} with real pictures for the 2.5D scenes."""
    pics = Path(workdir) / "pics"
    tmp = Path(workdir)
    pics.mkdir(parents=True, exist_ok=True)
    objects, backgrounds = {}, {}
    jobs, aliases = [], {}
    for it in refs:
        k = it["key"]
        m = ready.get(k)
        if it.get("use") not in (None, "reference") or it.get("pure_effect"):
            continue
        if m and m.get("kind") == "person":
            if BODY_PART.search(f"{k} {it.get('looks_like', '')}".replace("_", " ")):
                continue                            # a hand or an ear is not a whole person: the director draws it
            if any(j[0] == "person" for j in jobs):
                aliases[k] = next(j[1] for j in jobs if j[0] == "person")   # one person per reel, reused
                continue
            jobs.append(("person", k, it))
        elif m and m.get("path"):
            jobs.append(("model", k, dict(m, looks_like=it.get("looks_like", ""))))
        elif os.environ.get("PEXELS_API_KEY"):
            jobs.append(("photo", k, it))
    jobs = jobs[: int(S.get("max_objects", 8))]

    def run(job):
        kind, k, x = job
        try:
            return k, (render_model(k, x, pics, tmp) if kind == "model" else
                       render_person(k, x, pics, tmp) if kind == "person" else cutout(k, x, pics, tmp))
        except Exception as e:
            log(f"Picture for {k} failed: {str(e)[:150]}")
            return k, None
    with ThreadPoolExecutor(int(S.get("workers", 2))) as ex:
        for k, res in ex.map(run, jobs):
            if res:
                objects[k] = res
    for k, same in aliases.items():
        if same in objects:
            objects[k] = dict(objects[same], key=k)
    for i, place in enumerate(places[:3]):
        if os.environ.get("PEXELS_API_KEY"):
            bg = background(f"p{i + 1}", place, pics, tmp)
            if bg:
                backgrounds[bg["key"]] = bg
    log(f"Real pictures: {len(objects)} object(s) "
        + ", ".join(f"{k} ({v['kind']}: {v['source'][:40]})" for k, v in objects.items())
        + f"; {len(backgrounds)} photo background(s)")
    return {"objects": objects, "backgrounds": backgrounds}


def for_director(pics: dict) -> str:
    rows = []
    for k, v in pics.get("objects", {}).items():
        if v["kind"] == "person":
            rows.append(f'- "{k}": a REAL-LOOKING person, poses {list(v["poses"])} → K.person("{k}", {{x, y, h, pose}})'
                        f' and K.pose(sel, t, "point") to change pose. {v.get("looks", "")}')
        else:
            turn = "can turn (angles " + ", ".join(f"{a:g}" for a in v["angles"]) + ")" if len(v["angles"]) > 1 else "one view only"
            rows.append(f'- "{k}": a REAL picture of {v.get("looks") or k} (real size ~{v["real_m"]:.2f} m tall), {turn}'
                        f' → K.sprite("{k}", {{x, y, h, yaw}})')
    for k, v in pics.get("backgrounds", {}).items():
        rows.append(f'- background "{k}": a REAL photo of {v["place"]} with depth → K.photoBg("{k}", {{id}}) as the '
                    f'whole background; K.photoPan / K.photoPush move the camera through it in 3D')
    if not rows:
        return ""
    return ("REAL PICTURES READY (use them for these things INSTEAD of drawing them; draw only what has none):\n"
            + "\n".join(rows))


def sheet(pics: dict, out: Path) -> str:
    """One image with every real picture (a nice angle / first pose) and its name, for the director to look at."""
    from PIL import Image, ImageDraw
    tiles = []
    for k, v in pics.get("objects", {}).items():
        if v["kind"] == "person":
            f = list(v["poses"].values())[0]
        else:
            a = min(v["angles"], key=lambda x: abs(x + 20))
            f = v["files"].get(str(float(a))) or list(v["files"].values())[0]
        try:
            im = Image.open(f).convert("RGBA")
        except OSError:
            continue
        im.thumbnail((300, 300))
        tiles.append((k, im))
    for k, v in pics.get("backgrounds", {}).items():
        try:
            im = Image.open(v["layers"]["photo"]).convert("RGBA")
            im.thumbnail((300, 300))
            tiles.append((f"background {k}", im))
        except (OSError, KeyError):
            continue
    if not tiles:
        return ""
    cols = min(4, len(tiles))
    rows = (len(tiles) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * 320, rows * 350), (236, 236, 236))
    d = ImageDraw.Draw(canvas)
    try:
        from PIL import ImageFont
        font = ImageFont.load_default(size=26)
    except (TypeError, OSError):
        font = None
    for n, (k, im) in enumerate(tiles):
        x, y = (n % cols) * 320, (n // cols) * 350
        canvas.paste(im, (x + 10 + (300 - im.width) // 2, y + 40 + (300 - im.height)), im)
        d.text((x + 10, y + 6), f'"{k}"', fill=(20, 20, 20), font=font)
    canvas.save(out, quality=88)
    return str(out)


def manifest(pics: dict) -> dict:
    """What the scene pages load: relative file names under assets/pics/ (copied in by scene2d)."""
    out = {"objects": {}, "backgrounds": {}}
    for k, v in pics.get("objects", {}).items():
        if v["kind"] == "person":
            out["objects"][k] = {"kind": "person", "poses": {p: f"assets/pics/{k}/{p}/{Path(f).name}" for p, f in
                                                             v["poses"].items()}, "aspect": v["aspect"],
                                 "real_m": v.get("real_m", 1.72)}
        else:
            out["objects"][k] = {"kind": v["kind"], "angles": v["angles"],
                                 "files": {a: f"assets/pics/{k}/{Path(f).name}" for a, f in v["files"].items()},
                                 "aspect": v["aspect"], "real_m": v.get("real_m", 0.3)}
    for k, v in pics.get("backgrounds", {}).items():
        out["backgrounds"][k] = {"photo": f"assets/pics/bg_{k}/photo.jpg", "pan": f"assets/pics/bg_{k}/pan.png",
                                 "push": f"assets/pics/bg_{k}/push.png", "size": v["layers"]["size"]}
    return out

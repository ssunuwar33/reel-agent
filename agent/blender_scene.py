"""Blender (Cycles) scenes, written by Claude Code for each video and rendered headless.

Flow for one reel:
  1. director.plan()  → Claude writes one short Blender script per scene (using blender/kit.py)
                         plus the Poly Haven assets it wants (sky photo, textures, models)
  2. fetch_assets()   → downloads those free CC0 assets (cached between runs)
  3. check()          → every script is checked for safety, then test-built without rendering;
                         errors go back to Claude once for a fix
  4. render_scene()   → renders the frames with Cycles and turns them into a 1080x1920 clip
Any scene that still fails (or the time budget runs out) uses the Three.js version instead.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

from .config import CFG, ROOT, log

B = CFG.get("blender", {})
KIT_DIR = ROOT / "blender"
CACHE = Path(os.environ.get("REEL_ASSET_CACHE", Path.home() / ".cache" / "reel-agent-assets"))
W, H, FPS = CFG["video"]["width"], CFG["video"]["height"], CFG["video"]["fps"]

# ── safety check of Claude-written code ──────────────────────────────────────
ALLOWED_IMPORTS = {"kit", "math", "random", "mathutils", "bpy"}
BANNED_NAMES = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr",
                "delattr", "input", "breakpoint", "help", "exit", "quit", "memoryview", "classmethod", "staticmethod"}
BANNED_BPY = re.compile(r"bpy\.(ops\.(wm|render|script|preferences|import_|export_|image\.save|file|text|sound|"
                        r"anim\.keying_set_export)|app|utils|path|data\.(libraries|texts|batch_remove)|context\.window)")


def unsafe(code: str) -> str | None:
    """Returns a reason if the code does something a scene script must not do, else None."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return f"syntax error line {e.lineno}: {e.msg}"
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for m in mods:
                if m.split(".")[0] not in ALLOWED_IMPORTS:
                    return f"import of '{m}' is not allowed"
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            return f"'{node.id}' is not allowed"
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            return f"'{node.attr}' is not allowed"
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            return "global/nonlocal is not allowed"
    flat = re.sub(r"\s+", "", code)
    if BANNED_BPY.search(flat):
        return f"'{BANNED_BPY.search(flat).group(0)}' is not allowed"
    if re.search(r"\.filepath\s*=|\.save\(|\.write\(|os\.|sys\.|subprocess|socket|urllib|requests", code):
        return "file, network or system access is not allowed"
    return None


# ── Poly Haven assets (free, CC0) ────────────────────────────────────────────
API = "https://api.polyhaven.com"
_index: dict = {}


def _assets(kind: str) -> dict:
    if kind not in _index:
        f = CACHE / f"index_{kind}.json"
        if f.exists() and time.time() - f.stat().st_mtime < 7 * 86400:
            _index[kind] = json.loads(f.read_text())
        else:
            r = requests.get(f"{API}/assets", params={"t": kind}, timeout=30,
                             headers={"User-Agent": "reel-agent (github.com/ssunuwar33/reel-agent)"})
            r.raise_for_status()
            _index[kind] = r.json()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(_index[kind]))
    return _index[kind]


def _best(kind: str, query: str, must: list[str] | None = None) -> str | None:
    """Best Poly Haven asset for the words. must = at least one of these words has to be in its id/name
    (so a "snow" surface can't come back as sand and rocks)."""
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
    if not words:
        return None
    best, score = None, 0
    for aid, a in _assets(kind).items():
        hay = " ".join([aid.replace("_", " "), a.get("name", ""), " ".join(a.get("tags", [])),
                        " ".join(a.get("categories", []))]).lower()
        if must and not any(re.search(rf"\b{re.escape(m)}", f"{aid.replace('_', ' ')} {a.get('name', '')}".lower())
                            for m in must):
            continue
        s = sum(2 if re.search(rf"\b{re.escape(w)}\b", hay) else (1 if w in hay else 0) for w in words)
        s += a.get("download_count", 0) / 1e7      # prefer popular ones on ties
        if s > score:
            best, score = aid, s
    return best if score >= 2 else None


def _download(url: str, dest: Path) -> Path:
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(url, timeout=120, headers={"User-Agent": "reel-agent"})
        r.raise_for_status()
        dest.write_bytes(r.content)
    return dest


# real photo-scanned surfaces for the material presets the scenes use (Poly Haven search words)
SURFACE_QUERY = {"wood": "wood planks", "concrete": "concrete floor", "asphalt": "asphalt road", "brick": "red brick",
                 "rock": "rock ground", "sand": "beach sand", "grass": "grass ground", "snow": "snow ground",
                 "fabric": "fabric cloth", "iron": "metal plate", "steel": "brushed metal", "marble": "white marble",
                 "tiles": "white tiles", "plaster": "plaster wall", "leather": "leather", "carpet": "carpet",
                 "granite": "granite", "dirt": "dirt ground", "mud": "mud ground", "gravel": "gravel",
                 "bark": "tree bark", "cardboard": "cardboard", "rust": "rusty metal", "aluminium": "brushed metal",
                 "painted_metal": "painted metal"}
# the word(s) a real surface's own name must contain (snow must be snow, not "coast sand rocks")
SURFACE_MUST = {"wood": ["wood", "plank", "oak", "pine"], "concrete": ["concrete"], "asphalt": ["asphalt", "road"],
                "brick": ["brick"], "rock": ["rock", "stone"], "sand": ["sand"], "grass": ["grass"],
                "snow": ["snow"], "fabric": ["fabric", "cloth", "denim", "linen", "cotton"],
                "iron": ["metal", "iron", "steel"], "steel": ["metal", "steel"], "marble": ["marble"],
                "tiles": ["tile"], "plaster": ["plaster", "stucco"], "leather": ["leather"], "carpet": ["carpet", "rug"],
                "granite": ["granite"], "dirt": ["dirt", "soil", "ground"], "mud": ["mud"], "gravel": ["gravel"],
                "bark": ["bark"], "cardboard": ["cardboard"], "rust": ["rust"], "aluminium": ["metal", "aluminium"],
                "painted_metal": ["painted", "metal"]}
SKY_HDRI = {"day": "sunny meadow clear", "sunset": "sunset field", "sunrise": "sunrise field",
            "overcast": "overcast field", "indoor": "interior living room"}


def auto_wanted(plan: dict, wanted: dict) -> dict:
    """Adds what makes every scene look real without the director asking: a real sky photo for the sky the
    scenes use, and photo-scanned surfaces for the material presets they use (wood, concrete, fabric…)."""
    wanted = dict(wanted or {})
    code = "\n".join([str(plan.get("shared") or "")] + [str(s.get("code", "")) for s in plan.get("scenes", [])])
    used = re.findall(r"""(?:mat|ground)\(\s*["']([a-z_]+)["']""", code)
    counts = {}
    for u in used:
        u = {"floor": "concrete"}.get(u, u)
        if u in SURFACE_QUERY:
            counts[u] = counts.get(u, 0) + 1
    tex = dict(wanted.get("textures") or {})
    for k in sorted(counts, key=lambda k: -counts[k])[: int(B.get("auto_surfaces", 6))]:
        tex[f"_auto_{k}"] = SURFACE_QUERY[k]
    wanted["textures"] = tex
    kinds = re.findall(r"""sky\(\s*(?:kind\s*=\s*)?["']([a-z]+)["']""", code)
    if not wanted.get("hdri") and kinds:
        kind = max(set(kinds), key=kinds.count)
        if kind in SKY_HDRI:
            wanted["hdri"] = SKY_HDRI[kind]
    if "studio" in kinds:
        wanted["hdri_studio"] = "photo studio softbox"
    return wanted


def fetch_assets(wanted: dict) -> dict:
    """wanted = {"hdri": "desert sunset", "textures": {"key": "rusty metal"}, "models": {"key": "wooden chair"}}
    → local file paths for kit.ASSETS. Anything not found is simply left out."""
    out = {"hdri": None, "textures": {}, "models": {}}
    if not B.get("polyhaven", True) or not isinstance(wanted, dict):
        return out
    try:
        if wanted.get("hdri"):
            aid = _best("hdris", str(wanted["hdri"]))
            if aid:
                files = requests.get(f"{API}/files/{aid}", timeout=30).json()
                url = files["hdri"]["1k"]["hdr"]["url"]
                out["hdri"] = str(_download(url, CACHE / "hdri" / Path(url).name))
                log(f"Sky photo: {aid}")
        if wanted.get("hdri_studio"):              # studio scenes: lit and reflected by a real studio photo
            aid = _best("hdris", str(wanted["hdri_studio"]))
            if aid:
                files = requests.get(f"{API}/files/{aid}", timeout=30).json()
                url = files["hdri"]["1k"]["hdr"]["url"]
                out["hdri_studio"] = str(_download(url, CACHE / "hdri" / Path(url).name))
        asked = [(k, q) for k, q in (wanted.get("textures") or {}).items() if not str(k).startswith("_auto_")][:4]
        auto = [(k, q) for k, q in (wanted.get("textures") or {}).items() if str(k).startswith("_auto_")]
        for key, q in asked + auto:
            kind_ = str(key)[6:] if str(key).startswith("_auto_") else None
            aid = _best("textures", str(q), must=SURFACE_MUST.get(kind_) if kind_ else None)
            if not aid:
                continue
            files = requests.get(f"{API}/files/{aid}", timeout=30).json()
            tex = {}
            for k, name in (("diffuse", "Diffuse"), ("rough", "Rough"), ("normal", "nor_gl")):
                try:
                    url = files[name]["1k"]["jpg"]["url"]
                    tex[k] = str(_download(url, CACHE / "tex" / Path(url).name))
                except (KeyError, TypeError):
                    pass
            if tex:
                dims = (_assets("textures").get(aid) or {}).get("dimensions") or []
                if dims:
                    tex["size_m"] = max(0.1, float(max(dims)) / 1000)   # real width in metres (from mm)
                out["textures"][str(key)] = tex
                log(f"Texture {key}: {aid}")
        for key, q in list((wanted.get("models") or {}).items())[:4]:
            aid = _best("models", str(q))
            if not aid:
                continue
            files = requests.get(f"{API}/files/{aid}", timeout=30).json()
            try:
                g = files["gltf"]["1k"]["gltf"]
                base = CACHE / "models" / aid
                main = _download(g["url"], base / Path(g["url"]).name)
                for rel, inc in (g.get("include") or {}).items():
                    _download(inc["url"], base / rel)
                out["models"][str(key)] = str(main)
                log(f"Model {key}: {aid}")
            except (KeyError, TypeError):
                pass
    except Exception as e:
        log(f"Poly Haven assets unavailable ({str(e)[:150]}); using built-in skies and materials")
    return out


# ── build / render one scene in a separate Blender process ───────────────────
RUNNER = '''
import sys, json, time
sys.path.insert(0, {kit!r})
import kit
kit.init(duration={dur}, fps={fps}, res=({rw}, {rh}), samples={samples}, seed={seed}, assets=json.loads({assets!r}),
         bloom={bloom})
SCENE_CODE = {code!r}
try:
    exec(compile(SCENE_CODE, "scene", "exec"), {{"__name__": "scene"}})
except Exception as _e:
    import traceback
    _lines = SCENE_CODE.splitlines()
    _where = [f for f in traceback.extract_tb(_e.__traceback__) if f.filename == "scene"]
    _src = _lines[_where[-1].lineno - 1].strip() if _where and _where[-1].lineno <= len(_lines) else "?"
    _inkit = [f for f in traceback.extract_tb(_e.__traceback__) if f.filename.endswith("kit.py")]
    _kit = f" (inside kit.{{_inkit[-1].name}})" if _inkit else ""
    print(f"SCENE_ERROR: this line failed{{_kit}}: {{_src}} | {{type(_e).__name__}}: {{_e}}", file=sys.stderr)
    sys.exit(3)
kit.finish()
if {render}:
    kit.render_frames({out!r})
if {preview_t} is not None:          # one still frame, timed (used to check the look and estimate render time)
    import bpy
    _sc = bpy.context.scene
    _sc.frame_set(max(1, kit.frames({preview_t}) - 2))        # warm-up frame: pays the one-off start-up cost
    _sc.render.filepath = {out!r} + "/warmup.png"
    bpy.ops.render.render(write_still=False)
    _sc.frame_set(kit.frames({preview_t}))
    _sc.render.filepath = {out!r} + "/preview.png"
    _t0 = time.time()
    bpy.ops.render.render(write_still=True)
    print(f"PREVIEW_SECONDS {{time.time() - _t0:.3f}}")
    for _name, _t in (("preview_a", kit.DURATION * 0.08), ("preview_c", kit.DURATION * 0.95)):   # start + end
        _sc.frame_set(kit.frames(_t))
        _sc.render.filepath = {out!r} + "/" + _name + ".png"
        bpy.ops.render.render(write_still=True)
print("SCENE_OK")
'''


MODES = {   # resolution, samples, fps, bloom
    "full": (tuple(B.get("resolution", [540, 960])), int(B.get("samples", 6)), int(B.get("fps", 15)), True),
    "fast": ((540, 960), 5, 12, True),       # still sharp: only fewer pixels and samples than "full"
    "preview": ((270, 480), 4, int(B.get("fps", 15)), True),
}


def cost_factor(mode: str) -> float:
    """Relative render time per second of video vs. the preview settings."""
    (w, h), smp, fps, _ = MODES[mode]
    (pw, ph), psmp, _, _ = MODES["preview"]
    return (w * h) / (pw * ph) * (0.4 + 0.6 * smp / psmp) * fps


def _run(code: str, dur: float, out_dir: Path, assets: dict, seed: int, render: bool, timeout: int,
         mode: str = "full", preview_t=None) -> tuple[bool, str]:
    (rw, rh), samples, fps, bloom = MODES[mode]
    script = RUNNER.format(kit=str(KIT_DIR), dur=round(dur, 3), fps=fps, rw=rw, rh=rh, samples=samples, seed=seed,
                           assets=json.dumps(assets), code=code, render=render, out=str(out_dir), bloom=bloom,
                           preview_t=None if preview_t is None else round(float(preview_t), 3))
    f = out_dir.parent / f"_run_{seed}.py"
    f.write_text(script, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "YT_", "FB_", "GEMINI",
                                                                      "GH_", "GITHUB_TOKEN", "IG_", "PEXELS"))}
    try:
        r = subprocess.run([sys.executable, str(f)], capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"
    finally:
        f.unlink(missing_ok=True)
    ok = r.returncode == 0 and "SCENE_OK" in r.stdout
    err = "" if ok else _short_error(r.stderr or r.stdout)
    m = re.search(r"PREVIEW_SECONDS ([0-9.]+)", r.stdout)
    if ok and m:
        return ok, f"preview:{m.group(1)}"
    return ok, err


def _short_error(text: str) -> str:
    if "SCENE_ERROR:" in text:
        return text[text.index("SCENE_ERROR:"):][:900]
    lines = [l for l in text.splitlines() if l.strip() and not l.startswith(("EGL", "Read prefs", "Warning"))]
    tb = [l for l in lines if 'File "scene"' in l or "Error" in l or "error" in l]
    return "\n".join((tb or lines)[-6:])[-900:]


def available() -> bool:
    if not B.get("enabled", True):
        return False
    try:
        r = subprocess.run([sys.executable, "-c", "import bpy"], capture_output=True, timeout=120)
        return r.returncode == 0
    except Exception:
        return False


SLOW = [(re.compile(r"Volume|volume_|ShaderNodeVolume|SMOKE|FLUID|fluid_|quick_smoke|quick_fluid"),
         "real Blender volumes/smoke/fluids are far too slow here: use smoke(), steam(), fog() or flow() instead"),
        (re.compile(r"levels\s*=\s*([3-9])|render_levels\s*=\s*([3-9])"),
         "subdivision level 3+ is too slow: use level 1-2 or bevel"),
        (re.compile(r"particle_systems|ParticleSettings"), "particle systems are too slow: use flow()")]


def too_slow(code: str) -> str | None:
    for pat, why in SLOW:
        if pat.search(code):
            return why
    return None


def _strip(tmp: Path, dest: Path, dur: float) -> None:
    """Start | middle | end stills side by side, so the art review can see motion (and a subject leaving)."""
    from PIL import Image, ImageDraw
    shots = [(tmp / "preview_a.png", f"start {dur * 0.08:.1f}s"), (tmp / "preview.png", f"middle {dur * 0.6:.1f}s"),
             (tmp / "preview_c.png", f"end {dur * 0.95:.1f}s")]
    ims = [(Image.open(p).convert("RGB"), lab) for p, lab in shots if p.exists()]
    if len(ims) < 2:
        shutil.copy(tmp / "preview.png", dest)
        return
    w, h = ims[0][0].size
    out = Image.new("RGB", (len(ims) * (w + 6), h + 22), (255, 255, 255))
    d = ImageDraw.Draw(out)
    for k, (im, lab) in enumerate(ims):
        out.paste(im, (k * (w + 6), 22))
        d.text((k * (w + 6) + 4, 4), lab, fill=(0, 0, 0))
    out.save(dest)


def preview(code: str, dur: float, workdir: Path, assets: dict, seed: int) -> tuple[Path | None, float, str]:
    """Builds the scene and renders small stills from its start, middle and end (one strip image); the middle
    one is timed. → (png, seconds for one frame, error)"""
    tmp = workdir / f"pv_{seed}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    ok, info = _run(code, dur, tmp, assets, seed, render=False, timeout=300, mode="preview", preview_t=dur * 0.6)
    png = tmp / "preview.png"
    if ok and png.exists():
        shutil.copy(png, workdir / f"still_{seed}.png")        # a backup frame of this very scene
        keep = workdir / f"preview_{seed}.png"
        try:
            _strip(tmp, keep, dur)
        except Exception:
            shutil.move(str(png), keep)
        shutil.rmtree(tmp, ignore_errors=True)
        return keep, float(info.split(":")[1]) if info.startswith("preview:") else 1.0, ""
    shutil.rmtree(tmp, ignore_errors=True)
    return None, 0.0, info or "preview failed"


def check(code: str, dur: float, workdir: Path, assets: dict, seed: int) -> str | None:
    """None if the scene builds fine, else a short error for Claude to fix."""
    why = unsafe(code)
    if why:
        return f"not allowed: {why}"
    slow = too_slow(code)
    if slow:
        return f"too slow: {slow}"
    tmp = workdir / f"chk_{seed}"
    tmp.mkdir(parents=True, exist_ok=True)
    ok, err = _run(code, dur, tmp, assets, seed, render=False, timeout=180)
    shutil.rmtree(tmp, ignore_errors=True)
    return None if ok else (err or "failed to build")


def render_scene(code: str, dur: float, out_mp4: Path, workdir: Path, assets: dict, seed: int,
                 timeout: int, mode: str = "full") -> bool:
    frames_dir = workdir / f"bl_{seed}"
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True)
    t0 = time.time()
    ok, err = _run(code, dur, frames_dir, assets, seed, render=True, timeout=timeout, mode=mode)
    pngs = sorted(frames_dir.glob("f_*.png"))
    if not ok or len(pngs) < 2:
        log(f"Blender scene failed ({err[:300]})")
        return False
    fps_in = MODES[mode][2]
    smooth = f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1," if B.get("smooth", True) else f"fps={FPS},"
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", str(fps_in), "-i", str(frames_dir / "f_%04d.png"),
                        "-vf", f"{smooth}scale={W}:{H}:flags=lanczos,unsharp=5:5:0.6,setsar=1,format=yuv420p",
                        "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", str(out_mp4)],
                       capture_output=True, text=True)
    shutil.rmtree(frames_dir, ignore_errors=True)
    if r.returncode != 0:
        log(f"Encoding Blender frames failed: {r.stderr[-300:]}")
        return False
    log(f"Blender scene {seed} ({mode}): {len(pngs)} frames in {time.time() - t0:.0f}s")
    return True

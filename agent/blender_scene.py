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


def _best(kind: str, query: str) -> str | None:
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
    if not words:
        return None
    best, score = None, 0
    for aid, a in _assets(kind).items():
        hay = " ".join([aid.replace("_", " "), a.get("name", ""), " ".join(a.get("tags", [])),
                        " ".join(a.get("categories", []))]).lower()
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
        for key, q in list((wanted.get("textures") or {}).items())[:4]:
            aid = _best("textures", str(q))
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
kit.init(duration={dur}, fps={fps}, res=({rw}, {rh}), samples={samples}, seed={seed}, assets=json.loads({assets!r}))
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
print("SCENE_OK")
'''


def _run(code: str, dur: float, out_dir: Path, assets: dict, seed: int, render: bool, timeout: int) -> tuple[bool, str]:
    rw, rh = B.get("resolution", [540, 960])
    script = RUNNER.format(kit=str(KIT_DIR), dur=round(dur, 3), fps=int(B.get("fps", 15)), rw=rw, rh=rh,
                           samples=int(B.get("samples", 6)), seed=seed, assets=json.dumps(assets), code=code,
                           render=render, out=str(out_dir))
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


def check(code: str, dur: float, workdir: Path, assets: dict, seed: int) -> str | None:
    """None if the scene builds fine, else a short error for Claude to fix."""
    why = unsafe(code)
    if why:
        return f"not allowed: {why}"
    tmp = workdir / f"chk_{seed}"
    tmp.mkdir(parents=True, exist_ok=True)
    ok, err = _run(code, dur, tmp, assets, seed, render=False, timeout=180)
    shutil.rmtree(tmp, ignore_errors=True)
    return None if ok else (err or "failed to build")


def render_scene(code: str, dur: float, out_mp4: Path, workdir: Path, assets: dict, seed: int,
                 timeout: int) -> bool:
    frames_dir = workdir / f"bl_{seed}"
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True)
    t0 = time.time()
    ok, err = _run(code, dur, frames_dir, assets, seed, render=True, timeout=timeout)
    pngs = sorted(frames_dir.glob("f_*.png"))
    if not ok or len(pngs) < 2:
        log(f"Blender scene failed ({err[:300]})")
        return False
    fps_in = int(B.get("fps", 15))
    smooth = f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1," if B.get("smooth", True) else f"fps={FPS},"
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", str(fps_in), "-i", str(frames_dir / "f_%04d.png"),
                        "-vf", f"{smooth}scale={W}:{H}:flags=lanczos,unsharp=5:5:0.6,setsar=1,format=yuv420p",
                        "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", str(out_mp4)],
                       capture_output=True, text=True)
    shutil.rmtree(frames_dir, ignore_errors=True)
    if r.returncode != 0:
        log(f"Encoding Blender frames failed: {r.stderr[-300:]}")
        return False
    log(f"Blender scene {seed}: {len(pngs)} frames in {time.time() - t0:.0f}s")
    return True

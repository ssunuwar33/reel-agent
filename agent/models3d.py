"""Ready-made 3D models for the scenes, so real objects look real instead of being built from boxes.

For each real object the script shows (from references.cast()):
1. Sketchfab – searches free downloadable models whose licence needs NO credit (CC0 or Sketchfab Free Standard;
   never CC BY / NC / ND / Editorial, never models tagged "NoAI", never paid store models), under a detail
   limit. Claude looks at one grid of candidate thumbnails per object (next to the reference photo) and
   picks the best match, or none. The chosen model is downloaded (SKETCHFAB_TOKEN), its textures shrunk to
   phone-video size, and cached.
2. Sculta – for objects with no good free model, Claude writes a short Sculta model (a compact 3D modelling
   language built for AI agents) from the reference photos and Sculta builds it in under a second (.glb).
3. Anything still missing is built by the director in Blender as before.

The director then places these with kit.model(key, …) and animates them; Blender lights and films them.
Every model's name, author, licence and link is saved in models.json with the run (no credit is posted:
CC0 and Standard don't require it).
"""
import hashlib
import io
import json
import time
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import requests

from .config import CFG, ROOT, log
from .llm import ask_json

try:
    from .llm import set_step
except ImportError:
    def set_step(_name):
        pass

M = CFG.get("models3d", {})
API = "https://api.sketchfab.com/v3"
CACHE = Path(os.environ.get("REEL_ASSET_CACHE", Path.home() / ".cache" / "reel-agent-assets")) / "sketchfab"
SCULTA = ROOT / "node_modules" / ".bin" / "sculta"
NO_CREDIT = {"cc0", "free-st"}                  # CC0 and Sketchfab "Free Standard": no attribution required
                                                # ("st" is the paid store Standard licence: never used)
INTERESTING_PARTS = re.compile(r"wheel|tire|tyre|rim|door|lid|hatch|blade|propel|rotor|fan|wing|arm|leg|head|"
                               r"handle|cap|screen|valve|piston|gear|spring|engine|turbine|nozzle|fork|steer|"
                               r"bar|pedal|crank|chain|sprocket|seat|saddle|hinge|axle|lever|trigger|jaw|tail|"
                               r"neck|spoke|hub|shaft|pump|key|knob|dial|needle", re.I)


def _token() -> str:
    return os.environ.get("SKETCHFAB_TOKEN", "").strip()


def _headers() -> dict:
    h = {"User-Agent": "reel-agent/1.0"}
    if _token():
        h["Authorization"] = f"Token {_token()}"
    return h


# ── Sketchfab search ─────────────────────────────────────────────────────────
def _licence(lic, asked: str) -> str:
    """Search results give the licence as a label ("CC0 Public Domain", "Standard", "CC Attribution") or an
    object without a short code. Returns cc0 / st / other (anything we can't confirm is treated as other)."""
    if isinstance(lic, dict):
        if lic.get("slug"):
            return str(lic["slug"]).lower()
        text = " ".join(str(lic.get(k, "")) for k in ("label", "fullName", "name", "uri")).lower()
    else:
        text = str(lic or "").lower()
    if not text.strip():
        return asked                       # the search was already filtered to this licence
    if "attribution" in text or "cc by" in text or "editorial" in text or "noncommercial" in text:
        return "other"
    if "cc0" in text or "public domain" in text:
        return "cc0"
    if "free standard" in text or "free-st" in text:
        return "free-st"
    if "standard" in text:
        return "st"                        # the paid store licence → not allowed
    return "other"



_down = {"fails": 0, "off": False}


def _search_api(query: str, lic: str) -> list | None:
    """One licence's search results, from a 14-day cache or the API (with one retry). None = no answer."""
    key = hashlib.sha1(f"{query.lower()}|{lic}|{M.get('max_faces', 150000)}".encode()).hexdigest()[:16]
    cached = CACHE / "search" / f"{key}.json"
    fresh = cached.exists() and time.time() - cached.stat().st_mtime < 14 * 86400
    if fresh or _down["off"]:
        try:
            return json.loads(cached.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
    for attempt in range(2):
        try:
            r = requests.get(f"{API}/search", headers=_headers(), timeout=20, params={
                "type": "models", "q": query, "downloadable": "true", "license": lic, "count": 24,
                "max_face_count": int(M.get("max_faces", 150000))})
            r.raise_for_status()
            res = r.json().get("results", [])
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(res), encoding="utf-8")
            _down["fails"] = 0
            return res
        except (requests.RequestException, ValueError) as e:
            if attempt == 0:
                time.sleep(3)
                continue
            _down["fails"] += 1
            if _down["fails"] >= 3 and not _down["off"]:
                _down["off"] = True
                log(f"Sketchfab isn't responding ({str(e)[:80]}); using only saved searches for the rest of this run")
            else:
                log(f"Sketchfab search '{query}' ({lic}) failed: {str(e)[:120]}")
    try:                                    # an outage: fall back to an older saved answer if there is one
        return json.loads(cached.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def search(query: str, n: int) -> list[dict]:
    """Free, downloadable, no-credit models for a query, best first."""
    allowed = {str(x).lower() for x in M.get("licenses", ["cc0", "free-st"])} & NO_CREDIT
    found, seen = [], set()
    for lic in sorted(allowed):
        results = _search_api(query, lic)
        if not results:
            continue
        for m in results:
            uid = m.get("uid")
            slug = _licence(m.get("license"), lic)
            tags = {str(t.get("slug", t.get("name", ""))).lower() for t in (m.get("tags") or [])}
            if (not uid or uid in seen or slug not in allowed or not m.get("isDownloadable", True)
                    or m.get("isAgeRestricted") or (M.get("skip_noai", True) and tags & {"noai", "no-ai"})
                    or m.get("price") or int(m.get("faceCount") or 0) > int(M.get("max_faces", 150000))):
                continue
            seen.add(uid)
            thumbs = sorted((m.get("thumbnails") or {}).get("images", []), key=lambda t: t.get("width", 0))
            thumb = next((t["url"] for t in thumbs if t.get("width", 0) >= 256), thumbs[-1]["url"] if thumbs else None)
            found.append({"uid": uid, "name": m.get("name", ""), "license": slug,
                          "author": (m.get("user") or {}).get("displayName") or (m.get("user") or {}).get("username", ""),
                          "url": m.get("viewerUrl", f"https://sketchfab.com/3d-models/{uid}"),
                          "faces": m.get("faceCount", 0), "likes": m.get("likeCount", 0), "thumb": thumb})
    # relevance from the API first, popularity as a tie-break between the two licence lists
    found.sort(key=lambda c: -min(c["likes"], 200) / 200.0)
    return found[:n]


PHOTO_WORDS = {"single", "macro", "close", "closeup", "close-up", "up", "photo", "photograph", "profile", "view",
               "holding", "small", "object", "isolated", "side", "front", "top", "of", "the", "a", "an", "with",
               "and", "in", "on", "at", "detail", "shot", "image", "picture", "model", "3d"}


def _queries(it: dict) -> list[str]:
    """Short searches work best on Sketchfab: the item's model_search word(s), then 2 and 1 key words."""
    out = []
    if str(it.get("model_search", "")).strip():
        out.append(str(it["model_search"]).strip())
    words = [w for w in re.findall(r"[a-zA-Z0-9-]+", it.get("search", "")) if w.lower() not in PHOTO_WORDS]
    for q in (" ".join(words[-2:]) if len(words) >= 2 else "", words[-1] if words else ""):
        if q and q.lower() not in [o.lower() for o in out]:
            out.append(q)
    return out[:3]


def _grid(cands: list[dict], dest: Path) -> Path | None:
    """One contact sheet of numbered candidate thumbnails (cheap for Claude to look at)."""
    from PIL import Image, ImageDraw, ImageFont
    tiles = []
    for c in cands:
        try:
            r = requests.get(c["thumb"], timeout=20, headers={"User-Agent": "reel-agent"})
            r.raise_for_status()
            im = Image.open(io.BytesIO(r.content)).convert("RGB")
            im.thumbnail((256, 256))
            tile = Image.new("RGB", (256, 256), (30, 30, 30))
            tile.paste(im, ((256 - im.width) // 2, (256 - im.height) // 2))
            tiles.append(tile)
        except Exception:
            tiles.append(None)
    if not any(tiles):
        return None
    cols = 3
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 260, rows * 260), (255, 255, 255))
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28)
    except OSError:
        font = ImageFont.load_default()
    d = ImageDraw.Draw(sheet)
    for k, t in enumerate(tiles):
        x, y = (k % cols) * 260 + 2, (k // cols) * 260 + 2
        if t:
            sheet.paste(t, (x, y))
        d.rectangle((x, y, x + 40, y + 36), fill=(255, 214, 64))
        d.text((x + 10, y + 2), str(k + 1), font=font, fill=(0, 0, 0))
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, "JPEG", quality=85)
    return dest


PICK_SYSTEM = """You are a 3D art director choosing ready-made 3D models for an explainer video. You compare
candidate thumbnails with a real reference photo and pick the model that most looks like the real thing
(right type, shape, proportions, era, colour), realistic rather than cartoon or low-poly toy, and a single
clean object rather than a whole cluttered scene. Never pick a film, game or cartoon character, a franchise
item or anything built around someone else's logo or brand mascot.
BE STRICT ABOUT QUALITY: it must look at least as real as a good product photo. Reject mannequins, blocky or
ball-headed figures, low-poly or toy-like models, untextured grey/white clay models, broken or half-finished
models and anything that would look cheap next to a real photo. A wrong or cheap model is worse than none:
if no candidate is clearly good, answer 0 (the object is then built another way)."""


def pick(items: list[dict], cands: dict, grids: dict) -> dict:
    """→ {key: {"choice": index (1-based, 0 = none), "size_m": real-world largest side in metres}}"""
    lines, images = [], []
    for it in items:
        key = it["key"]
        if key not in grids:
            continue
        images.append(str(grids[key]))
        ref = next((c["path"] for c in it.get("images", []) if c.get("path")), None)
        if ref:
            images.append(ref)
        names = "; ".join(f"{k + 1}: {c['name'][:60]} ({c['faces'] // 1000}k faces)" for k, c in enumerate(cands[key]))
        lines.append(f"- {key} = \"{it['search']}\" ({it.get('look_for', '')}). Grid: {Path(grids[key]).name}"
                     + (f", reference photo: {Path(ref).name}" if ref else "") + f". Candidates: {names}")
    if not lines:
        return {}
    prompt = ("For each object, open its candidate grid (numbered tiles) and its reference photo, then pick.\n"
              + "\n".join(lines) + "\n\nAlso give each object's real-world size: its LARGEST side in metres "
              "(a jar 0.15, a van 4.4, a camel 3, a stadium 260). OUTPUT JSON ONLY: "
              "{\"picks\": {\"<key>\": {\"choice\": 2, \"size_m\": 4.4, \"why\": \"short\"}}}")
    set_step("models")
    out = ask_json(PICK_SYSTEM, prompt, max_tokens=2000, images=images)
    res = {}
    for k, v in (out.get("picks") or {}).items():
        if isinstance(v, dict):
            try:
                res[k] = {"choice": int(v.get("choice") or 0), "size_m": float(v.get("size_m") or 0) or None,
                          "why": str(v.get("why", ""))[:120]}
            except (TypeError, ValueError):
                continue
    return res


# ── download ─────────────────────────────────────────────────────────────────
def _shrink_textures(folder: Path, px: int) -> None:
    from PIL import Image
    for f in folder.rglob("*"):
        if f.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            continue
        try:
            im = Image.open(f)
            if max(im.size) <= px:
                continue
            im.thumbnail((px, px))
            im.save(f)
        except Exception:
            pass


def download(c: dict) -> Path | None:
    """Downloads one model (glTF zip) into the cache → path of its .gltf/.glb, or None."""
    base = CACHE / c["uid"]
    done = next(iter(sorted(base.rglob("*.gltf")) + sorted(base.rglob("*.glb"))), None) if base.exists() else None
    if done:
        return done
    try:
        r = requests.get(f"{API}/models/{c['uid']}/download", headers=_headers(), timeout=30)
        r.raise_for_status()
        info = r.json()
        g = info.get("gltf") or info.get("glb")
        if not g or not g.get("url"):
            return None
        if g.get("size") and g["size"] > float(M.get("max_download_mb", 80)) * 1e6:
            log(f"Sketchfab model {c['name'][:40]} is too big to download ({g['size'] / 1e6:.0f} MB), skipped")
            return None
        data = requests.get(g["url"], timeout=180).content
    except (requests.RequestException, ValueError) as e:
        log(f"Sketchfab download failed for {c['name'][:40]}: {str(e)[:120]}")
        return None
    base.mkdir(parents=True, exist_ok=True)
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for m in z.infolist():            # safe extraction (no paths outside the folder)
                target = (base / m.filename).resolve()
                if base.resolve() in target.parents and not m.is_dir():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(z.read(m))
    else:
        (base / "model.glb").write_bytes(data)
    _shrink_textures(base, int(M.get("texture_px", 1024)))
    return next(iter(sorted(base.rglob("*.gltf")) + sorted(base.rglob("*.glb"))), None)


def _parts(path: Path) -> list[str]:
    """Names of movable-looking parts (wheels, doors, lids…) from a .gltf, so the director can animate them."""
    if path.suffix != ".gltf":
        return []
    try:
        nodes = json.loads(path.read_text(encoding="utf-8")).get("nodes", [])
    except (OSError, ValueError):
        return []
    names = []
    for n in nodes:
        nm = str(n.get("name", ""))
        if nm and INTERESTING_PARTS.search(nm) and nm not in names:
            names.append(nm)
    top = [n for n in names if not any(n != o and n.startswith(o) for o in names)]   # WHEEL_LF, not its sub-meshes
    return top[:12]


# ── Sculta fallback ──────────────────────────────────────────────────────────
SCULTA_SYSTEM = """You are a 3D modeller writing Sculta-Pipe, a compact modelling language (spec below). You
build clean, recognisable, realistic-proportioned models of real objects from reference photos: correct
silhouette and proportions first, then the key details (rims, handles, panels, bevels), with realistic
materials (mat(name, color=(r,g,b), metallic=, roughness=, transmission=)).
COLOUR EVERY PART like the real object in the photo (black rubber tyres, silver metal spokes, painted frame,
brown leather saddle, clear glass, red lid…) with a fitting roughness/metallic. Never leave parts plain
white or grey unless the real thing is. Pipe a material onto each part: part = shape(...) | mat("name", color=(r,g,b)). Z is up, units are metres,
the object stands on z=0 centred on x=y=0. Use only the syntax in the spec.
EVERY line must assign a name (part = expr); never write a bare expression on its own line. Write each
statement on ONE line. The LAST line must be  <key> = union([part1, part2, ...])  so it exports as one model."""


def _sculta_spec() -> str:
    try:
        r = subprocess.run([str(SCULTA), "spec"], capture_output=True, text=True, timeout=30)
        return r.stdout[:6000]
    except (OSError, subprocess.SubprocessError):
        return ""


def sculta_build(items: list[dict], sizes: dict, workdir: Path) -> dict:
    """Claude writes a Sculta model for each item; Sculta builds it → {key: path to .glb}."""
    if not items or not SCULTA.exists():
        return {}
    spec = _sculta_spec()
    if not spec:
        return {}
    out_dir = workdir / "sculta"
    out_dir.mkdir(parents=True, exist_ok=True)
    images, lines = [], []
    for it in items:
        ref = next((c["path"] for c in it.get("images", []) if c.get("path")), None)
        if ref:
            images.append(ref)
        size = sizes.get(it["key"]) or "realistic"
        lines.append(f"- {it['key']}: \"{it['search']}\" ({it.get('look_for', '')}); largest side {size} m"
                     + (f"; reference photo {Path(ref).name}" if ref else ""))
    prompt = (f"SCULTA-PIPE SPEC:\n{spec}\n\nModel each of these objects (one script each; the LAST line must be "
              "one union([...]) of all its parts so it exports as one model):\n" + "\n".join(lines)
              + "\n\nOUTPUT JSON ONLY: {\"models\": {\"<key>\": \"<Sculta-Pipe code>\"}}")
    set_step("models")
    try:
        codes = (ask_json(SCULTA_SYSTEM, prompt, max_tokens=6000, images=images or None).get("models") or {})
    except Exception as e:
        log(f"Sculta models skipped ({str(e)[:150]})")
        return {}
    built = {}
    for key, code in codes.items():
        if not isinstance(code, str) or key not in {i["key"] for i in items}:
            continue
        for attempt in range(2):
            src, glb = out_dir / f"{key}.sculta", out_dir / f"{key}.glb"
            code = _name_bare_lines(code)
            src.write_text(code, encoding="utf-8")
            r = subprocess.run([str(SCULTA), "eval", "--out", str(glb), str(src)], capture_output=True, text=True,
                               timeout=120)
            if r.returncode == 0 and glb.exists():
                built[key] = str(glb)
                break
            err = (r.stdout + r.stderr).strip()[-600:]
            if attempt == 0:
                try:
                    fix = ask_json(SCULTA_SYSTEM, f"SCULTA-PIPE SPEC:\n{spec}\n\nThis model of {key} failed:\n{code}\n\n"
                                   f"ERROR:\n{err}\n\nFix it. OUTPUT JSON ONLY: {{\"code\": \"...\"}}", max_tokens=4000)
                    code = str(fix.get("code") or code)
                except Exception:
                    break
            else:
                log(f"Sculta could not build {key}: {err[:150]}")
    return built


def _name_bare_lines(code: str) -> str:
    """Sculta rejects a mesh expression that isn't assigned to a name; give such lines a name."""
    out, n = [], 0
    for line in code.splitlines():
        s = line.strip()
        top = re.sub(r"\([^()]*\)", "", s)
        while re.search(r"\([^()]*\)", top):
            top = re.sub(r"\([^()]*\)", "", top)
        if (s and not s.startswith(("#", "|", "def ", "del(")) and "=" not in top.split("|")[0]
                and re.match(r"^[a-z_]+\(", s)):
            n += 1
            line = f"part_{n} = {s}"
        out.append(line)
    return "\n".join(out)


# ── main entry ───────────────────────────────────────────────────────────────
def find(refs: list[dict], workdir: Path) -> dict:
    """→ {key: {"path", "size_m", "parts", "source", "name", "author", "license", "url"}} for kit.model()."""
    if not M.get("enabled", True):
        return {}
    items = [it for it in refs if it.get("use") == "reference"][: int(M.get("max_models", 6))]
    if not items:
        return {}
    sources = M.get("sources", ["sketchfab", "sculta"])
    ready, sizes, cands, grids = {}, {}, {}, {}
    if "sketchfab" in sources:
        if not _token():
            log("No SKETCHFAB_TOKEN → skipping Sketchfab models (add the secret to use real downloaded models)")
        else:
            for it in items:
                cs, used = [], ""
                for q in _queries(it):
                    cs, used = search(q, int(M.get("candidates", 6))), q
                    if cs:
                        break
                log(f"Sketchfab: {len(cs)} free no-credit candidate(s) for {it['key']} ('{used}')")
                if cs:
                    cands[it["key"]] = cs
                    g = _grid(cs, workdir / "models" / f"{it['key']}_candidates.jpg")
                    if g:
                        grids[it["key"]] = g
            picks = {}
            if grids:
                try:
                    picks = pick(items, cands, grids)
                except Exception as e:
                    log(f"Model picking failed ({str(e)[:150]})")
            for it in items:
                p = picks.get(it["key"]) or {}
                if p.get("size_m"):
                    sizes[it["key"]] = p["size_m"]
                k = p.get("choice", 0)
                if not (1 <= k <= len(cands.get(it["key"], []))):
                    if it["key"] in grids:
                        log(f"No good Sketchfab match for {it['key']}" + (f" ({p['why']})" if p.get("why") else ""))
                    continue
                c = cands[it["key"]][k - 1]
                path = download(c)
                if path:
                    ready[it["key"]] = {"path": str(path), "size_m": p.get("size_m"), "parts": _parts(path),
                                        "source": "sketchfab", "name": c["name"], "author": c["author"],
                                        "license": {"cc0": "CC0", "free-st": "Sketchfab Free Standard"}.get(c["license"], c["license"]),
                                        "url": c["url"]}
                    log(f"Model for {it['key']}: \"{c['name'][:50]}\" by {c['author']} ({ready[it['key']]['license']})")
    missing = [it for it in items if it["key"] not in ready][: int(M.get("sculta_max", 3))]
    if missing and "sculta" in sources:
        for key, path in sculta_build(missing, sizes, workdir).items():
            ready[key] = {"path": path, "size_m": sizes.get(key), "parts": [], "source": "sculta",
                          "name": key, "author": "built by the agent (Sculta)", "license": "own work", "url": ""}
            log(f"Model for {key}: built with Sculta")
    left = [it["key"] for it in items if it["key"] not in ready]
    if left:
        log("No ready model for: " + ", ".join(left) + " → the director builds them")
    (workdir / "models.json").write_text(json.dumps(ready, indent=1, ensure_ascii=False), encoding="utf-8")
    return ready


def for_director(ready: dict) -> str:
    """The ready models, as lines for the director's prompt."""
    rows = []
    for k, m in ready.items():
        size = f"{m['size_m']:g}" if m.get("size_m") else "<realistic size>"
        parts = f"; movable parts: {', '.join(m['parts'])}" if m.get("parts") else ""
        rows.append(f'- model("{k}", loc=(x, y, z), rot=(0, 0, angle), size={size})  ← {m["name"][:60]} '
                    f'({m["source"]}); size = its real largest side in metres{parts}')
    return "\n".join(rows)


def cleanup_cache(max_gb: float = 2.0) -> None:
    """Keeps the model cache under ~2 GB (oldest models removed first)."""
    if not CACHE.exists():
        return
    dirs = sorted((d for d in CACHE.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime)
    total = sum(f.stat().st_size for d in dirs for f in d.rglob("*") if f.is_file())
    while dirs and total > max_gb * 1e9:
        d = dirs.pop(0)
        total -= sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
        shutil.rmtree(d, ignore_errors=True)

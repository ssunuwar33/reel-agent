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
import math
import os
import time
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
CATEGORIES = {"animals-pets", "architecture", "art-abstract", "cars-vehicles", "characters-creatures",
              "cultural-heritage-history", "electronics-gadgets", "fashion-style", "food-drink", "furniture-home",
              "music", "nature-plants", "news-politics", "people", "places-travel", "science-technology",
              "sports-fitness", "weapons-military"}


def _search_api(query: str, lic: str, sort: str = "", category: str = "", rigged: bool = False) -> list | None:
    """One search's results, from a 14-day cache or the API (with one retry). None = no answer."""
    key = hashlib.sha1(f"{query.lower()}|{lic}|{sort}|{category}|{rigged}".encode()).hexdigest()[:16]
    cached = CACHE / "search" / f"{key}.json"
    fresh = cached.exists() and time.time() - cached.stat().st_mtime < 14 * 86400
    if fresh or _down["off"]:
        try:
            return json.loads(cached.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
    params = {"type": "models", "q": query, "downloadable": "true", "license": lic, "count": 24}
    if sort:
        params["sort_by"] = sort
    if category in CATEGORIES:
        params["categories"] = category
    if rigged:
        params["rigged"] = "true"
    for attempt in range(2):
        try:
            r = requests.get(f"{API}/search", headers=_headers(), timeout=20, params=params)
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


def _usable(m: dict, allowed: set, lic: str) -> str | None:
    """The model's licence code if it may be used (no credit, downloadable, not NoAI, not paid…), else None."""
    slug = _licence(m.get("license"), lic)
    tags = {str(t.get("slug", t.get("name", ""))).lower() for t in (m.get("tags") or [])}
    if (not m.get("uid") or slug not in allowed or not m.get("isDownloadable", True) or m.get("isAgeRestricted")
            or (M.get("skip_noai", True) and tags & {"noai", "no-ai"}) or m.get("price")
            or int(m.get("faceCount") or 0) > int(M.get("max_faces_search", 2000000))):
        return None
    return slug


def search(queries, n: int, category: str = "", rigged: bool = False) -> list[dict]:
    """Free, downloadable, no-credit models, best first. Searches every name the object goes by, each both by
    relevance and by likes (the best-made models are the most liked), plus within its category and, for things
    that move their body, models with a skeleton. Everything is merged and ranked: relevant AND well liked wins.
    Detailed models are kept (Blender simplifies them when they're loaded)."""
    if isinstance(queries, str):
        queries = [queries]
    allowed = {str(x).lower() for x in M.get("licenses", ["cc0", "free-st"])} & NO_CREDIT
    runs = []
    for q in [q for q in queries if q][:3]:
        for lic in sorted(allowed):
            runs.append((q, lic, "", "", False))
            runs.append((q, lic, "-likeCount", "", False))
            if category in CATEGORIES:
                runs.append((q, lic, "", category, False))
            if rigged:
                runs.append((q, lic, "-likeCount", "", True))
    found: dict[str, dict] = {}
    for q, lic, sort, cat, rig in runs:
        results = _search_api(q, lic, sort, cat, rig)
        if not results:
            continue
        for rank, m in enumerate(results):
            slug = _usable(m, allowed, lic)
            if not slug:
                continue
            uid = m["uid"]
            rel = 1.0 / (1 + rank) if not sort else 0.35 / (1 + rank)   # relevance lists count more than like lists
            rel *= 1.0 if q == queries[0] else 0.7                       # the main name counts more than synonyms
            if uid in found:
                found[uid]["_rel"] += rel
                found[uid]["_hits"] += 1
                continue
            thumbs = sorted((m.get("thumbnails") or {}).get("images", []), key=lambda t: t.get("width", 0))
            thumb = next((t["url"] for t in thumbs if t.get("width", 0) >= 256), thumbs[-1]["url"] if thumbs else None)
            found[uid] = {"uid": uid, "name": m.get("name", ""), "license": slug,
                          "author": (m.get("user") or {}).get("displayName") or (m.get("user") or {}).get("username", ""),
                          "url": m.get("viewerUrl", f"https://sketchfab.com/3d-models/{uid}"),
                          "faces": m.get("faceCount", 0), "likes": m.get("likeCount", 0),
                          "views": m.get("viewCount", 0), "rigged": bool(rig or m.get("isRigged")),
                          "animations": int(m.get("animationCount") or 0), "thumb": thumb, "_rel": rel, "_hits": 1,
                          "tags": [str(t.get("slug", t.get("name", ""))) for t in (m.get("tags") or [])][:20]}

    def score(c):
        pop = math.log10(1 + c["likes"]) / 3 + math.log10(1 + c["views"]) / 15       # ~0-1.3
        found_often = 0.15 * (c["_hits"] - 1)                                     # turns up in several searches
        return c["_rel"] + found_often + 0.6 * pop + (0.3 if rigged and c["rigged"] else 0)
    ranked = sorted(found.values(), key=score, reverse=True)
    for c in ranked:
        c.pop("_rel", None)
        c.pop("_hits", None)
    return ranked[:n]


# ── other free, no-credit sources: Poly Haven (CC0) and NASA 3D Resources (copyright-free) ──────────
NASA_INDEX = Path(__file__).parent / "data" / "nasa3d.json"
PH_THUMB = "https://cdn.polyhaven.com/asset_img/thumbs/{}.png?width=256&height=256"


def _score(hay: str, queries: list[str]) -> float:
    """How well a name/tag text matches the searches (main search counts most; whole words count double)."""
    hay = " " + re.sub(r"[^a-z0-9]+", " ", hay.lower()) + " "
    best = 0.0
    for qi, q in enumerate(queries):
        words = [w for w in re.findall(r"[a-z0-9]+", q.lower()) if len(w) > 2]
        if not words:
            continue
        hit = sum(2 if f" {w} " in hay or f" {w}s " in hay else (1 if w in hay else 0) for w in words)
        s = hit / len(words) * (1.0 if qi == 0 else 0.75)
        best = max(best, s)
    return best


_ph_down = {"off": False}


def search_polyhaven(queries: list[str], n: int = 2) -> list[dict]:
    """Photoreal CC0 models from Poly Haven (everyday objects, furniture, tools, plants, rocks)."""
    if "polyhaven" not in M.get("sources", []) or _ph_down["off"]:
        return []
    try:
        from .blender_scene import _assets
        assets = _assets("models")
    except Exception as e:
        _ph_down["off"] = True
        log(f"Poly Haven model list unavailable ({str(e)[:100]})")
        return []
    found = []
    for aid, a in assets.items():
        hay = " ".join([aid.replace("_", " "), a.get("name", ""), " ".join(a.get("tags", [])),
                        " ".join(a.get("categories", []))])
        s = _score(hay, queries)
        if s >= 1.5:
            s += 0.5 * _score(aid.replace("_", " ") + " " + a.get("name", ""), queries[:1])   # named for it: better
            found.append((s + a.get("download_count", 0) / 1e7, aid, a))
    found.sort(reverse=True)
    return [{"uid": f"polyhaven:{aid}", "name": a.get("name", aid), "license": "cc0", "author": "Poly Haven",
             "url": f"https://polyhaven.com/a/{aid}", "faces": int(a.get("polycount") or 0), "likes": 0,
             "views": int(a.get("download_count") or 0), "thumb": PH_THUMB.format(aid), "source": "polyhaven",
             "kind": "model", "asset": aid} for _, aid, a in found[:n]]


BK_API = "https://www.blenderkit.com/api/v1"
BK_LICENCES = {"cc_zero": "cc0", "royalty_free": "bk-rf"}     # both: commercial use, no credit needed
_bk = {"fails": 0, "scene": None}


def _bk_headers() -> dict:
    return {"User-Agent": "reel-agent (github.com/ssunuwar33/reel-agent)", "Accept": "application/json"}


def _bk_search(query: str) -> list | None:
    key = hashlib.sha1(f"bk|{query.lower()}".encode()).hexdigest()[:16]
    cached = CACHE / "search" / f"{key}.json"
    if cached.exists() and time.time() - cached.stat().st_mtime < 14 * 86400:
        try:
            return json.loads(cached.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    if _bk["fails"] >= 2:
        return None
    from urllib.parse import quote_plus
    url = (f"{BK_API}/search/?query={quote_plus(query)}+asset_type:model+order:-score,_score"
           f"&dict_parameters=1&page_size=24")
    try:
        r = requests.get(url, headers=_bk_headers(), timeout=25)
        r.raise_for_status()
        res = r.json().get("results", [])
    except (requests.RequestException, ValueError) as e:
        _bk["fails"] += 1
        log(f"BlenderKit search '{query}' failed: {str(e)[:120]}")
        return None
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text(json.dumps(res), encoding="utf-8")
    return res


def search_blenderkit(queries: list[str], n: int = 3) -> list[dict]:
    """BlenderKit's FREE models only (CC0 or Royalty Free: commercial use, no credit), realistic ones first:
    tens of thousands of everyday props, furniture, food, tools, plants and vehicles."""
    if "blenderkit" not in M.get("sources", []):
        return []
    found = {}
    for qi, q in enumerate([q for q in queries if q][:2]):
        for rank, a in enumerate(_bk_search(q) or []):
            lic = BK_LICENCES.get(str(a.get("license", "")).lower())
            dp = a.get("dictParameters") or {}
            faces = int(float(dp.get("faceCount") or 0))
            if (not lic or not a.get("isFree") or a.get("isPrivate") or dp.get("sexualizedContent") in (True, "true")
                    or faces > int(M.get("max_faces_search", 2000000)) or not a.get("files")):
                continue
            uid = f"blenderkit:{a.get('assetBaseId') or a.get('id')}"
            style = str(dp.get("modelStyle", "")).lower()
            rel = (1.0 / (1 + rank)) * (1.0 if qi == 0 else 0.7) + (0.25 if style in ("", "realistic") else -0.4)
            if uid in found:
                found[uid]["_rel"] += rel
                continue
            thumb = a.get("thumbnailMiddleUrl") or a.get("thumbnailSmallUrl")
            author = (a.get("author") or {}).get("fullName") or "BlenderKit artist"
            found[uid] = {"uid": uid, "name": a.get("name", ""), "license": lic, "author": author,
                          "url": f"https://www.blenderkit.com/asset-gallery-detail/{a.get('id')}/",
                          "faces": faces, "likes": 0, "views": 0, "thumb": thumb, "source": "blenderkit",
                          "kind": "model", "files": a["files"], "_rel": rel + float(a.get("score") or 0) / 2000}
    ranked = sorted(found.values(), key=lambda c: -c["_rel"])
    for c in ranked:
        c.pop("_rel", None)
    return ranked[:n]


def _bk_download(c: dict, base: Path) -> Path | None:
    """Signed download of a free BlenderKit model: a small-texture .blend when there is one, else the original."""
    import uuid
    done = next(iter(sorted(base.glob("*.blend")) + sorted(base.rglob("*.glb"))), None) if base.exists() else None
    if done:
        return done
    files = {f.get("fileType"): f for f in c.get("files") or [] if f.get("downloadUrl")}
    f = files.get("resolution_1K") or files.get("resolution_2K") or files.get("blend")
    if not f:
        return None
    size = int(f.get("fileUploadSize") or 0)
    if size > float(M.get("max_download_mb", 80)) * 1e6:
        log(f"BlenderKit model {c['name'][:40]} is too big ({size / 1e6:.0f} MB), skipped")
        return None
    _bk["scene"] = _bk["scene"] or str(uuid.uuid4())
    r = requests.get(f["downloadUrl"], params={"scene_uuid": _bk["scene"]}, headers=_bk_headers(), timeout=30)
    r.raise_for_status()
    info = r.json()
    urls = [p.get("url") for p in info.get("filePaths") or [] if str(p.get("url", "")).startswith("https://")]
    urls += [info["filePath"]] if str(info.get("filePath", "")).startswith("https://") else []
    for url in urls:
        try:
            data = requests.get(url, timeout=300).content
        except requests.RequestException:
            continue
        base.mkdir(parents=True, exist_ok=True)
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for m in z.infolist():
                    target = (base / m.filename).resolve()
                    if base.resolve() in target.parents and not m.is_dir():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(z.read(m))
        elif data[:7] == b"BLENDER" or data[:2] in (b"\x1f\x8b", b"(\xb5"):   # plain or compressed .blend
            (base / "model.blend").write_bytes(data)
        elif data[:4] == b"glTF":
            (base / "model.glb").write_bytes(data)
        else:
            continue
        return next(iter(sorted(base.rglob("*.blend")) + sorted(base.rglob("*.glb")) + sorted(base.rglob("*.gltf"))),
                    None)
    return None


def search_nasa(queries: list[str], n: int = 2) -> list[dict]:
    """NASA 3D Resources: spacecraft, rockets, rovers, asteroids, and real planet/moon maps for globes."""
    if "nasa" not in M.get("sources", []):
        return []
    try:
        idx = json.loads(NASA_INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    from urllib.parse import quote
    raw = idx["raw"]
    found = []
    for kind, rows in (("planet", idx.get("textures", [])), ("model", idx.get("models", []))):
        for r in rows:
            s = _score(r["name"], queries)
            if s >= 1.5:
                found.append((s + (0.3 if kind == "planet" else 0), kind, r))
    found.sort(key=lambda x: -x[0])
    out = []
    for _, kind, r in found[:n]:
        urls = r.get("image_urls") or [raw + quote(r["image"] if kind == "planet" else r["glb"])]
        thumb = r.get("thumb_url") or (raw + quote(r["thumb"]) if r.get("thumb") else None)
        out.append({"uid": f"nasa:{r['name']}", "name": r["name"] + (" (real map, wrapped on a globe)" if kind == "planet" else ""),
                    "license": "nasa", "author": "NASA", "url": idx["source"], "faces": 0, "likes": 0, "views": 0,
                    "thumb": thumb, "source": "nasa", "kind": kind, "file": urls[0], "files": urls})
    return out


def _download_other(c: dict) -> Path | None:
    """Poly Haven / NASA downloads → local .gltf/.glb (or the map image for a planet globe)."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", c["uid"])[:120]
    base = CACHE / safe
    try:
        if c["source"] == "blenderkit":
            return _bk_download(c, base)
        if c["source"] == "polyhaven":
            done = next(iter(sorted(base.rglob("*.gltf"))), None) if base.exists() else None
            if done:
                return done
            files = requests.get(f"https://api.polyhaven.com/files/{c['asset']}", timeout=30,
                                 headers={"User-Agent": "reel-agent"}).json()
            g = files["gltf"]["1k"]["gltf"]
            from .blender_scene import _download
            main = _download(g["url"], base / Path(g["url"]).name)
            for rel, inc in (g.get("include") or {}).items():
                _download(inc["url"], base / rel)
            return main
        if c["source"] == "nasa":
            name = "map" + Path(c["file"]).suffix.lower() if c["kind"] == "planet" else "model.glb"
            dest = base / name
            if not dest.exists():
                r = None
                for url in c.get("files") or [c["file"]]:          # first source that answers wins
                    try:
                        r = requests.get(url, timeout=300, headers={"User-Agent": "reel-agent (github.com/ssunuwar33/reel-agent)"})
                        r.raise_for_status()
                        name = "map" + (Path(url.split("?")[0]).suffix.lower() or ".jpg") if c["kind"] == "planet" else name
                        dest = base / name
                        break
                    except requests.RequestException:
                        r = None
                if r is None:
                    raise RuntimeError("no download source answered")
                if len(r.content) > float(M.get("max_download_mb", 80)) * 1e6:
                    log(f"NASA file {c['name'][:40]} is too big ({len(r.content) / 1e6:.0f} MB), skipped")
                    return None
                base.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(r.content)
                if c["kind"] == "planet":
                    _shrink_textures(base, 2048)
            return dest
    except Exception as e:
        log(f"{c['source']} download failed for {c['name'][:40]}: {str(e)[:120]}")
    return None


# ── library: models that worked before are offered first next time ──────────────
LIBRARY = CACHE.parent / "model_library.json"


def _lib_key(word: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(word).lower()).strip()


def library_get(it: dict) -> list[dict]:
    try:
        lib = json.loads(LIBRARY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for w in [it.get("model_search", ""), *it.get("model_alts", []), it.get("key", "").replace("_", " ")]:
        for c in lib.get(_lib_key(w), []):
            if c["uid"] not in {o["uid"] for o in out}:
                out.append(dict(c, used_before=True))
    return out[:3]


def library_add(it: dict, c: dict) -> None:
    try:
        lib = json.loads(LIBRARY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lib = {}
    k = _lib_key(it.get("model_search") or it.get("key", "").replace("_", " "))
    if not k:
        return
    keep = {x: c[x] for x in ("uid", "name", "license", "author", "url", "faces", "likes", "views", "rigged",
                              "animations", "thumb", "source", "kind", "asset", "file", "files") if x in c}
    entries = [e for e in lib.get(k, []) if e.get("uid") != c["uid"]]
    old = next((e for e in lib.get(k, []) if e.get("uid") == c["uid"]), {})
    keep["uses"] = int(old.get("uses", 0)) + 1
    lib[k] = sorted([keep] + entries, key=lambda e: -e.get("uses", 0))[:5]
    LIBRARY.parent.mkdir(parents=True, exist_ok=True)
    LIBRARY.write_text(json.dumps(lib, indent=1, ensure_ascii=False), encoding="utf-8")


PHOTO_WORDS = {"single", "macro", "close", "closeup", "close-up", "up", "photo", "photograph", "profile", "view",
               "holding", "small", "object", "isolated", "side", "front", "top", "of", "the", "a", "an", "with",
               "and", "in", "on", "at", "detail", "shot", "image", "picture", "model", "3d"}


def _queries(it: dict) -> list[str]:
    """Short searches work best on Sketchfab: the item's model_search word(s), then 2 and 1 key words."""
    out = []
    for q in [it.get("model_search", ""), *it.get("model_alts", [])]:
        if str(q).strip() and str(q).strip().lower() not in [o.lower() for o in out]:
            out.append(str(q).strip())
    if out:                     # the recipe's base model is what to search for, not the script's words
        return out[:4]
    words = [w for w in re.findall(r"[a-zA-Z0-9-]+", it.get("search", "")) if w.lower() not in PHOTO_WORDS]
    for q in (" ".join(words[-2:]) if len(words) >= 2 else "", words[-1] if words else ""):
        if q and q.lower() not in [o.lower() for o in out]:
            out.append(q)
    return out[:4]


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
        if cands[k].get("used_before"):
            d.rectangle((x + 44, y, x + 70, y + 36), fill=(80, 200, 120))
            d.text((x + 48, y + 2), "*", font=font, fill=(0, 0, 0))
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, "JPEG", quality=85)
    return dest


TOY_WORDS = re.compile(r"low[\s_-]?poly|lowpoly|\bps1\b|\bpsx\b|\bn64\b|playstation|retro game|styli[sz]ed|cartoon|"
                       r"\btoon|voxel|pixel|chibi|kawaii|minecraft|roblox|clay|sculpt(ing)? practice|\bwip\b|"
                       r"doodle|game ?jam|\bfanart\b|\bcute\b", re.I)


def realistic(c: dict) -> bool:
    """Drops candidates that announce themselves as toy-like (low poly, PS1, stylised, cartoon…) or are far too
    simple to look real. Poly Haven and NASA are always real scans/models."""
    if c.get("source") in ("polyhaven", "nasa", "library"):
        return True
    text = f"{c.get('name', '')} {' '.join(c.get('tags') or [])}"
    if TOY_WORDS.search(text):
        return False
    faces = int(c.get("faces") or 0)
    return not (0 < faces < 300)


PICK_SYSTEM = """You are a 3D art director choosing ready-made 3D models for an explainer video. You compare
candidate thumbnails with a real reference photo and pick the model that most looks like the real thing
(right type, shape, proportions, era, colour), realistic rather than cartoon or low-poly toy, and a single
clean object rather than a whole cluttered scene. Never pick a film, game or cartoon character, a franchise
item or anything built around someone else's logo or brand mascot.
BE STRICT ABOUT QUALITY: it must look at least as real as a good product photo. Reject mannequins, blocky or
ball-headed figures, low-poly or toy-like models, untextured grey/white clay models, broken or half-finished
models and anything that would look cheap next to a real photo. A wrong or cheap model is worse than none:
if no candidate is clearly good, answer 0 (the object is then built another way).
IT MUST BE THAT EXACT THING: a carrot cake is not a Christmas pudding, a popcorn bucket is not a popcorn kernel,
a toy car is not a car. A different (even similar) object is 0.
You pick the BASE object a 3D artist would build it from: for a comet, a good asteroid or rock (the tail is added
later); for a shooting star, a small rock. A flat world map marked "real map, wrapped on a globe" is the right
pick for a planet, moon or the Earth."""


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
        names = "; ".join(f"{k + 1}: {c['name'][:60]} ({c.get('source', 'sketchfab')}, {c['faces'] // 1000}k faces, "
                          f"{c.get('likes', 0)} likes"
                          + (", has a skeleton" if c.get("rigged") else "")
                          + (", worked well in an earlier video" if c.get("used_before") else "") + ")"
                          for k, c in enumerate(cands[key]))
        recipe = (f" Real look: {it['looks_like']}" if it.get("looks_like") else "") + (
            f" The base object to find is \"{it['model_search']}\"; effects ({', '.join(it['effects'])}) are added "
            "later, so pick the plain base object." if it.get("effects") and it.get("model_search") else "")
        lines.append(f"- {key} = \"{it['search']}\" ({it.get('look_for', '')}).{recipe} Grid: {Path(grids[key]).name}"
                     + (f", reference photo: {Path(ref).name}" if ref else "")
                     + (" — it must move its body in the story: prefer one with a skeleton" if it.get("moves_body") else "")
                     + f". Candidates: {names}")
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
    """Downloads one model into the cache → path of its .gltf/.glb (or a planet's map image), or None."""
    if c.get("source") in ("polyhaven", "nasa", "blenderkit"):
        return _download_other(c)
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
    # every thing the reel shows gets searched (planets and main textures too); pure effects and backdrops don't
    items = [it for it in refs if not it.get("pure_effect") and it.get("use") in ("reference", "texture")
             and (it.get("use") == "reference" or it.get("main"))][: int(M.get("max_models", 8))]
    if not items:
        return {}
    sources = M.get("sources", ["sketchfab", "polyhaven", "nasa", "sculta"])
    ready, sizes, cands, grids = {}, {}, {}, {}
    try:
        from .humans import available as people_ok
        people = people_ok()
    except Exception:
        people = False
    if people:                       # people (and hands) are made as real dressed humans in Blender, not searched
        for it in [it for it in items if is_person(it)]:
            ready[it["key"]] = {"path": "", "kind": "person", "size_m": 1.75, "parts": [], "source": "MakeHuman",
                                "name": "real-looking dressed person", "author": "MakeHuman (MPFB)",
                                "license": "CC0", "url": "https://static.makehumancommunity.org/mpfb.html",
                                "effects": it.get("effects", []), "looks_like": it.get("looks_like", ""),
                                "main": it.get("main", True)}
            log(f"Model for {it['key']}: a real-looking person (MakeHuman, CC0)")
        items = [it for it in items if it["key"] not in ready]
    use_sf = "sketchfab" in sources and bool(_token())
    if "sketchfab" in sources and not use_sf:
        log("No SKETCHFAB_TOKEN → searching only Poly Haven and NASA (add the secret for Sketchfab too)")
    n_c = int(M.get("candidates", 9))
    for it in items:
        qs = _queries(it)
        lib = library_get(it)
        other = search_nasa(qs, 2) + search_polyhaven(qs, 2) + search_blenderkit(qs, 3)
        sf = search(qs, n_c, it.get("category", ""), it.get("moves_body", False)) if use_sf else []
        cs, seen = [], set()
        toys = [c for c in lib + other + sf if not realistic(c)]
        if toys:
            log(f"Skipped {len(toys)} toy-like model(s) for {it['key']}: " + "; ".join(c["name"][:30] for c in toys[:4]))
        for c in lib + other + sf:
            if c["uid"] not in seen and realistic(c):
                seen.add(c["uid"])
                cs.append(c)
        cs = cs[:n_c]
        by = {}
        for c in cs:
            src = "earlier videos" if c.get("used_before") else c.get("source", "sketchfab")
            by[src] = by.get(src, 0) + 1
        log(f"Models: {len(cs)} free no-credit candidate(s) for {it['key']} ({', '.join(qs)}): "
            + (", ".join(f"{v} {k}" for k, v in by.items()) or "none"))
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
    lic_name = {"cc0": "CC0", "free-st": "Sketchfab Free Standard", "nasa": "NASA (copyright-free)",
                "bk-rf": "BlenderKit Royalty Free (no credit needed)"}
    for it in items:
        p = picks.get(it["key"]) or {}
        if p.get("size_m"):
            sizes[it["key"]] = p["size_m"]
        k = p.get("choice", 0)
        if not (1 <= k <= len(cands.get(it["key"], []))):
            if it["key"] in grids:
                log(f"No good model for {it['key']}" + (f" ({p['why']})" if p.get("why") else ""))
            continue
        c = cands[it["key"]][k - 1]
        path = download(c)
        if not path:
            continue
        library_add(it, c)
        ready[it["key"]] = {"path": str(path), "kind": c.get("kind", "model"), "size_m": p.get("size_m"),
                            "parts": _parts(path) if c.get("kind", "model") == "model" else [],
                            "rigged": c.get("rigged", False), "animations": c.get("animations", 0),
                            "source": c.get("source", "sketchfab"), "name": c["name"], "author": c["author"],
                            "license": lic_name.get(c["license"], c["license"]), "url": c["url"],
                            "effects": it.get("effects", []), "looks_like": it.get("looks_like", ""),
                            "main": it.get("main", True)}
        log(f"Model for {it['key']}: \"{c['name'][:50]}\" by {c['author']} ({ready[it['key']]['license']})"
            + (f" + effects {', '.join(it['effects'])}" if it.get("effects") else ""))
    # Sculta builds from shapes, so only things the planner marked as simple shapes (a jar, a can, a box);
    # never people, hands, animals, vehicles or complex machines: those come from real models or stay off-frame
    complex_cats = {"people", "characters-creatures", "animals-pets", "cars-vehicles", "weapons-military"}
    # in the 2.5D engine a main object with no model is otherwise drawn by hand, which looks far worse than a
    # Sculta model rendered with real materials (glass, metal, wood) — so main objects are always tried too
    two_d = str(CFG.get("video", {}).get("engine", "")) == "2d"
    missing = [it for it in items if it["key"] not in ready
               and (it.get("simple_shape") or (two_d and it.get("main"))) and not it.get("moves_body")
               and it.get("category", "") not in complex_cats
               and not re.search(r"hand|person|man|woman|people|child|animal|bike|bicycle|car|truck|van|engine",
                                 f"{it['key']} {it.get('model_search', '')}", re.I)]
    missing = sorted(missing, key=lambda it: not it.get("main"))[: int(M.get("sculta_max", 3))]   # main things first
    if missing and "sculta" in sources:
        for key, path in sculta_build(missing, sizes, workdir).items():
            ready[key] = {"path": path, "size_m": sizes.get(key), "parts": [], "source": "sculta",
                          "name": key, "author": "built by the agent (Sculta)", "license": "own work", "url": ""}
            log(f"Model for {key}: built with Sculta")
    left = [it["key"] for it in items if it["key"] not in ready]
    if left:
        log("No ready model for: " + ", ".join(left) + " → the director keeps them off-frame (no shape-built fakes)")
    (workdir / "models.json").write_text(json.dumps(ready, indent=1, ensure_ascii=False), encoding="utf-8")
    return ready


PERSON_WORDS = re.compile(r"\b(person|people|man|men|woman|women|boy|girl|child|children|kid|kids|worker|driver|"
                          r"crowd|student|chef|cook|doctor|nurse|runner|athlete|human|hiker|player|shopper|"
                          r"passenger|customer|someone|viewer|hand|hands|arm|face)\b", re.I)


def is_person(it: dict) -> bool:
    return it.get("category") == "people" or bool(PERSON_WORDS.search(
        f"{it.get('key', '').replace('_', ' ')} {it.get('model_search', '')}"))


EFFECT_WORDS = re.compile(r"\b(steam|smoke|fire|flame|heat|light|lightning|electricity|spark|sound|wind|air|gas|"
                          r"glow|energy|current|wave|vapou?r|pressure|magnet(ic|ism)?)\b", re.I)


def check_main(topic: dict, workdir: Path) -> dict | None:
    """Right after the topic is chosen (before any script or voice): is there a REAL, realistic model of the
    one thing the video must show? Uses the same search + picture check as later (and remembers the pick, so
    it isn't paid twice). Raises SkipReel when there isn't, so another topic is tried straight away."""
    main = str(topic.get("main_object") or "").strip()
    if not main or not M.get("enabled", True) or not M.get("check_main_early", True):
        return None
    qs = [str(q).strip() for q in (topic.get("model_search") or []) if str(q).strip()][:3]
    if not qs:            # no base-object words from research: leave it to the casting step (its 3D-artist recipe)
        return None
    item = {"key": re.sub(r"[^a-z0-9]+", "_", qs[0].lower()).strip("_")[:40] or "main", "use": "reference",
            "model_search": qs[0], "model_alts": qs[1:], "looks_like": main, "main": True, "search": main,
            "effects": ["the state described (added later in Blender)"], "look_for": f"a realistic {qs[0]}"}
    if is_person(item) or is_person({"key": main}) or (EFFECT_WORDS.search(qs[0]) and len(qs[0].split()) <= 2):
        return None                                   # people are made in Blender; effects are drawn
    workdir.mkdir(parents=True, exist_ok=True)
    ready = find([item], workdir)
    if ready.get(item["key"]):
        log(f"Main thing '{main}' can be shown with a real model: {ready[item['key']].get('name', '')}")
        return ready[item["key"]]
    from .writer import SkipReel
    raise SkipReel(f"Can't show this topic well: no realistic 3D model of its main thing ({main})",
                   topic.get("topic", ""))


def for_director(ready: dict, refs: list[dict] | None = None) -> str:
    """The ready models and every item's recipe (real look, base model, effects), as lines for the director."""
    rows = []
    for k, m in ready.items():
        size = f"{m['size_m']:g}" if m.get("size_m") else "<realistic size>"
        fx = f"; ADD EFFECTS: {', '.join(m['effects'])}" if m.get("effects") else ""
        look = f"; real look: {m['looks_like']}" if m.get("looks_like") else ""
        if m.get("kind") == "person":
            rows.append(f'- {k}: person(loc=(x, y, 0), pose=..., gender=..., age=..., skin=..., outfit=...)  ← a REAL-LOOKING '
                        f'dressed person (MakeHuman){look}{fx}; for a hand, film this person\'s hand(p) up close')
            continue
        if m.get("kind") == "planet":
            rows.append(f'- planet("{k}", radius=<r>, loc=(x, y, z))  ← a real globe with {m["name"][:50]}{look}{fx}')
            continue
        parts = f"; movable parts: {', '.join(m['parts'])}" if m.get("parts") else ""
        rows.append(f'- model("{k}", loc=(x, y, z), rot=(0, 0, angle), size={size})  ← {m["name"][:60]} '
                    f'({m["source"]}); size = its real largest side in metres{parts}{look}{fx}')
    for it in refs or []:
        if it["key"] in ready:
            continue
        fx = ", ".join(it.get("effects") or [])
        if it.get("pure_effect"):
            rows.append(f'- {it["key"]}: EFFECT ONLY (no model needed): {fx or "effect"}'
                        + (f'; real look: {it["looks_like"]}' if it.get("looks_like") else ""))
        elif it.get("use") in ("reference", "texture"):
            rows.append(f'- {it["key"]}: NO REAL MODEL FOUND → keep it off-frame or show only its effect'
                        + (f" ({fx})" if fx else "") + ", never build it from shapes. The line that names it is "
                        "shown with the READY things instead (what it does to them), never an empty frame")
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

"""Reference pictures for the 3D scenes.

1. cast()  – Claude reads the approved script and lists the real things each scene needs
             (e.g. "Burj Khalifa", "Voyager 1 spacecraft") and any real photo that would fit on screen
             (an Earth map, a city skyline for a backdrop).
2. fetch() – searches free sources (Wikimedia Commons, NASA Image Library, Openverse) and downloads 2-3
             pictures per item, with their licence.

Pictures are mainly REFERENCES: Claude looks at them to model the object (shape, proportions, colours).
Only public-domain / CC0 pictures (no credit needed) may be SHOWN in the video (texture, backdrop, screen).
"""
import json
import re
from pathlib import Path

import requests

from .config import CFG, log
from .llm import ask_json

try:
    from .llm import set_step
except ImportError:
    def set_step(_name):
        pass

R = CFG.get("references", {})
UA = {"User-Agent": "reel-agent/1.0 (https://github.com/ssunuwar33/reel-agent; educational shorts)"}
FREE_TO_SHOW = re.compile(r"(^|\b)(cc0|cc-?zero|public ?domain|pdm|no restrictions|no known copyright|nasa)\b", re.I)

CAST_SYSTEM = """You are a 3D art director preparing a reel. For an explainer script you work out what each thing
REALLY looks like and how a 3D artist would make it: which real 3D model it is built from, and which effects
(fire, smoke, glow…) are added on top. You never copy words from the script blindly: a "shooting star" is a
small rock with a fire trail, a "comet" is a lumpy rock-and-ice ball with a glowing tail."""

EFFECTS = ("fire_trail", "glow_trail", "tail", "glow", "flame", "smoke", "steam", "sparks", "drops", "splash",
           "flow", "light_rays", "lightning")


def cast(script: dict, scenes: list[dict]) -> list[dict]:
    """→ [{"key", "search", "scenes": [n], "use": "reference"|"texture"|"backdrop"|"screen", "look_for"}]"""
    lines = [{"n": i + 1, "text": sc.get("text", "")} for i, sc in enumerate(scenes)]
    prompt = f"""VIDEO: {script.get('title', '')}
SCENES: {json.dumps(lines, ensure_ascii=False)}

List up to {int(R.get('max_items', 8))} items:
- Every specific real object, building, vehicle, machine, animal or place the scenes show (things a viewer
  would recognise if modelled right). Skip generic things (a box, a ball, the sky). Think in real situations,
  not words: "your eyes see blue" needs a PERSON looking up (item "person"), not an eye; "your hand feels the
  heat" needs a hand (or person). List a body part on its own only if the topic is how that organ works.
- use "reference" for things to MODEL (most items).
- use "texture" for a real photo to wrap ON a model (e.g. "Earth blue marble map", "Moon surface map").
- use "backdrop" for a real photo to put BEHIND the scene (e.g. "Dubai skyline at dusk").
- use "screen" for a real photo to show ON a screen in the scene.
- "search": 2-5 plain words that find a clear photo of exactly it (e.g. "Burj Khalifa", "Voyager spacecraft
  model", "stadium cooling vents seats"). "look_for": what matters about its look (shape, parts, colours).
- THE RECIPE (most important). Think like a 3D artist: what does it REALLY look like, what real object is it
  made from, which effects make it read right?
  * "looks_like": one plain sentence of its real look ("a dark lumpy ball of rock and ice, with a long glowing
    tail pointing away from the Sun").
  * "model_search": 1-2 plain words for the REAL BASE OBJECT to find as a ready-made 3D model — what it is
    made of, not the script's word: comet → "asteroid"; shooting star / meteor → "small rock"; Earth →
    "earth"; boiling kettle → "kettle"; volcano → "volcano"; rain cloud → "cloud". Use the bare object name.
  * "model_alts": 1-2 other plain names for that base model ("rock", "meteorite").
  * "effects": what is added on top, ONLY from: fire_trail, glow_trail, tail, glow, flame, smoke, steam,
    sparks, drops, splash, flow, light_rays, lightning. (shooting star → ["fire_trail", "sparks"]; comet →
    ["tail", "glow"]; kettle → ["steam"]; heat leaving a fridge → ["flow"]). [] if none.
  * "pure_effect": true if there is NOTHING to model, only an effect (lightning, a steam cloud, light rays, a
    splash, heat or air moving); then "model_search" is "".
  * "main": true if the story is about this thing (the viewer must see it to understand); false for minor
    things.
- "category": the closest 3D-site category: animals-pets, architecture, cars-vehicles, characters-creatures,
  cultural-heritage-history, electronics-gadgets, fashion-style, food-drink, furniture-home, music,
  nature-plants, people, places-travel, science-technology, sports-fitness, weapons-military.
- "simple_shape": true ONLY if the real thing really is a simple geometric object that looks right built
  from a few basic shapes (a jar, a can, a ball, a box, a plain cup, a plate, a sign, a sphere-like sun
  or planet with a texture); false for anything with many parts or organic shapes (machines, devices,
  vehicles, people, hands, animals, plants, food, tools, furniture).
- "moves_body": true if the story needs it to move its own body (a person walking or pushing, an animal
  running, a hand grabbing), so a model with a skeleton is wanted.

- Planets, moons, the Sun and Earth are items too (use "reference", model_search "earth" / "moon" / "mars"…):
  they are modelled as real textured globes.

OUTPUT JSON ONLY: {{"items": [{{"key": "short_snake_case", "search": "...", "looks_like": "...", "model_search": "...",
"model_alts": ["..."], "effects": [], "pure_effect": false, "main": true, "scenes": [1, 3], "category": "...",
"simple_shape": false, "moves_body": false, "use": "reference", "look_for": "..."}}]}}"""
    set_step("references")
    out = ask_json(CAST_SYSTEM, prompt, max_tokens=3000)
    items = []
    for it in (out.get("items") or [])[: int(R.get("max_items", 8))]:
        if isinstance(it, dict) and it.get("search"):
            key = re.sub(r"[^a-z0-9_]+", "_", str(it.get("key") or it["search"]).lower()).strip("_")[:40] or "item"
            items.append({"key": key, "search": str(it["search"])[:80],
                          "scenes": [int(n) for n in (it.get("scenes") or []) if str(n).isdigit()],
                          "use": it.get("use") if it.get("use") in ("reference", "texture", "backdrop", "screen") else "reference",
                          "look_for": str(it.get("look_for", ""))[:200],
                          "model_search": str(it.get("model_search") or "")[:40],
                          "model_alts": [str(a)[:40] for a in (it.get("model_alts") or []) if str(a).strip()][:2]
                          if isinstance(it.get("model_alts"), list) else [],
                          "category": re.sub(r"[^a-z-]", "", str(it.get("category") or "").lower())[:30],
                          "moves_body": bool(it.get("moves_body")),
                          "simple_shape": it.get("simple_shape") is True,
                          "looks_like": str(it.get("looks_like") or "")[:200],
                          "effects": [e for e in (it.get("effects") or []) if e in EFFECTS][:4]
                          if isinstance(it.get("effects"), list) else [],
                          "pure_effect": it.get("pure_effect") is True,
                          "main": it.get("main") is not False})
    for it in items:                       # a pure effect has nothing to search for
        if it["pure_effect"]:
            it["model_search"], it["model_alts"] = "", []
    log("Shopping list: " + "; ".join(
        f"{i['key']} = " + ("effect only" if i["pure_effect"] else f"model '{i['model_search'] or i['search']}'")
        + (f" + {', '.join(i['effects'])}" if i["effects"] else "") + (" [main]" if i["main"] else "")
        for i in items))
    return items


# ── sources ─────────────────────────────────────────────────────────────────
def _commons(q: str, n: int) -> list[dict]:
    r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=20, params={
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": n * 2,
        "gsrsearch": f"{q} filetype:bitmap", "prop": "imageinfo", "iiprop": "url|extmetadata|mime|size",
        "iiurlwidth": 900})
    r.raise_for_status()
    pages = sorted((r.json().get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    out = []
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        if not str(ii.get("mime", "")).startswith("image/") or ii.get("mime") == "image/svg+xml":
            continue
        if min(ii.get("width", 0), ii.get("height", 0)) < 300:
            continue
        meta = ii.get("extmetadata") or {}
        lic = re.sub("<[^>]+>", "", (meta.get("LicenseShortName") or {}).get("value", ""))
        out.append({"url": ii.get("thumburl") or ii.get("url"), "source": "Wikimedia Commons",
                    "page": ii.get("descriptionurl", ""), "license": lic,
                    "title": p.get("title", "").replace("File:", "")})
    return out[:n]


def _nasa(q: str, n: int) -> list[dict]:
    r = requests.get("https://images-api.nasa.gov/search", headers=UA, timeout=20,
                     params={"q": q, "media_type": "image", "page_size": n * 2})
    r.raise_for_status()
    out = []
    for it in (r.json().get("collection") or {}).get("items", [])[: n * 2]:
        links = [l for l in it.get("links", []) if l.get("render") == "image"]
        if not links:
            continue
        d = (it.get("data") or [{}])[0]
        out.append({"url": links[0]["href"], "source": "NASA Image Library", "page": "",
                    "license": "NASA (public domain)", "title": d.get("title", "")})
    return out[:n]


def _openverse(q: str, n: int) -> list[dict]:
    r = requests.get("https://api.openverse.org/v1/images/", headers=UA, timeout=20,
                     params={"q": q, "page_size": n * 2, "mature": "false"})
    r.raise_for_status()
    out = []
    for it in r.json().get("results", []):
        lic = f"{it.get('license', '')} {it.get('license_version', '')}".strip()
        out.append({"url": it.get("thumbnail") or it.get("url"), "source": "Openverse", "page": it.get("foreign_landing_url", ""),
                    "license": "CC0" if it.get("license") in ("cc0", "pdm") else lic, "title": it.get("title", "")})
    return out[:n]


SOURCES = {"commons": _commons, "nasa": _nasa, "openverse": _openverse}
SPACEY = re.compile(r"\b(space|nasa|planet|moon|mars|jupiter|saturn|galaxy|nebula|rocket|satellite|spacecraft|probe|"
                    r"telescope|voyager|asteroid|comet|orbit|iss|astronaut|earth from|sun\b|solar)", re.I)


def _save(url: str, dest: Path) -> bool:
    try:
        r = requests.get(url, headers=UA, timeout=30)
        r.raise_for_status()
        if len(r.content) < 2000:
            return False
        dest.write_bytes(r.content)
        try:   # keep them small: Claude only needs ~800 px
            from PIL import Image
            im = Image.open(dest).convert("RGB")
            im.thumbnail((900, 900))
            im.save(dest, "JPEG", quality=85)
        except Exception:
            pass
        return True
    except Exception:
        return False


def fetch(items: list[dict], workdir: Path) -> list[dict]:
    """Downloads pictures for each item → items with "images": [{"path", "license", "free_to_show", ...}]."""
    folder = workdir / "refs"
    folder.mkdir(parents=True, exist_ok=True)
    per = int(R.get("images_per_item", 3))
    order = R.get("sources", ["commons", "nasa", "openverse"])
    for it in items:
        found = []
        srcs = [s for s in order if s != "nasa" or SPACEY.search(it["search"])]
        for s in srcs:
            if len(found) >= per:
                break
            try:
                for c in SOURCES[s](it["search"], per):
                    if len(found) >= per or not c.get("url"):
                        continue
                    dest = folder / f"{it['key']}_{len(found) + 1}.jpg"
                    if _save(c["url"], dest):
                        c.update(path=str(dest), free_to_show=bool(FREE_TO_SHOW.search(c.get("license", ""))))
                        found.append(c)
            except Exception as e:
                log(f"Reference search {s} '{it['search']}' failed: {str(e)[:120]}")
        it["images"] = found
        log(f"References for {it['key']}: {len(found)} picture(s)"
            + (f", {sum(c['free_to_show'] for c in found)} free to show" if found else ""))
    (workdir / "references.json").write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
    return items


def photos_for_kit(items: list[dict]) -> dict:
    """{key: path} of the pictures that may appear on screen (public domain / CC0 only)."""
    out = {}
    for it in items:
        for c in it.get("images", []):
            if c.get("free_to_show"):
                out[it["key"]] = c["path"]
                break
    return out


def images_for_director(items: list[dict], limit: int = 12) -> list[str]:
    """The best 1-2 pictures per item, up to `limit`."""
    first = [it["images"][0]["path"] for it in items if it.get("images")]
    second = [it["images"][1]["path"] for it in items if len(it.get("images", [])) > 1]
    return (first + second)[:limit]

"""Step 4b — find a matching stock video clip for every scene (free Pexels API)."""
import hashlib
import os

import requests

from .config import CACHE, log

API = "https://api.pexels.com/videos/search"


def _pick_file(video: dict) -> dict | None:
    files = [f for f in video.get("video_files", []) if f.get("link") and f.get("width")]
    portrait = [f for f in files if f["height"] > f["width"] and f["width"] >= 720]
    pool = portrait or [f for f in files if f["height"] >= 720]
    return min(pool, key=lambda f: f["width"] * f["height"]) if pool else None


def _search(query: str, orientation: str | None) -> list:
    params = {"query": query, "per_page": 10, "size": "medium"}
    if orientation:
        params["orientation"] = orientation
    r = requests.get(API, params=params, headers={"Authorization": os.environ["PEXELS_API_KEY"]},
                     timeout=30)
    r.raise_for_status()
    return r.json().get("videos", [])


def find_clips(scenes: list[dict], durations: list[float]) -> list:
    """Returns one local file path (or None → animated background) per scene."""
    if not os.environ.get("PEXELS_API_KEY"):
        log("No PEXELS_API_KEY — using animated backgrounds")
        return [None] * len(scenes)

    CACHE.mkdir(exist_ok=True)
    used, paths = set(), []
    for scene, dur in zip(scenes, durations):
        path = None
        query = scene.get("visual") or scene["text"][:40]
        try:
            videos = _search(query, "portrait") or _search(query, None)
            videos.sort(key=lambda v: v["duration"] < dur)  # long-enough clips first, keep relevance order
            for v in videos:
                if v["id"] in used:
                    continue
                f = _pick_file(v)
                if not f:
                    continue
                path = CACHE / f"pexels_{v['id']}_{hashlib.md5(f['link'].encode()).hexdigest()[:6]}.mp4"
                if not path.exists():
                    with requests.get(f["link"], stream=True, timeout=120) as r:
                        r.raise_for_status()
                        with open(path, "wb") as out:
                            for chunk in r.iter_content(1 << 20):
                                out.write(chunk)
                used.add(v["id"])
                break
        except Exception as e:  # never fail the whole reel over one clip
            log(f"B-roll search failed for '{query}': {e}")
            path = None
        log(f"Scene clip '{query}': {'found' if path else 'animated background'}")
        paths.append(path)
    return paths

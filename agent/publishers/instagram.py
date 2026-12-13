"""Publishes the reel to Instagram (Instagram Graph API, resumable upload — no public URL needed)."""
import os
import re
import time
from pathlib import Path

import requests

from ..config import CFG, log


def _check(r: requests.Response, step: str) -> None:
    """Raise with Meta's own error message (not just '400 Bad Request')."""
    if r.ok:
        return
    try:
        err = r.json().get("error", {})
        msg = err.get("error_user_msg") or err.get("message") or r.text[:300]
    except ValueError:
        msg = r.text[:300]
    raise RuntimeError(f"Instagram {step} failed ({r.status_code}): {msg}")


def post(video_path: str, meta: dict) -> str:
    ver = CFG["posting"]["instagram_api_version"]
    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    ig_user = os.environ.get("IG_USER_ID", "").strip()
    if not token or not ig_user:
        raise RuntimeError("IG_USER_ID / IG_ACCESS_TOKEN secret is missing or empty: add both in "
                           "GitHub → Settings → Secrets and variables → Actions")
    graph = f"https://graph.facebook.com/{ver}"
    tags = " ".join("#" + h for h in meta["instagram_hashtags"][:5])  # Instagram allows max 5
    body = re.sub(r"(?<!\w)#\w+", "", meta["instagram_caption"]).strip()  # keep total hashtags ≤ 5
    caption = f"{body[:2000]}\n\n{tags}"

    # 1) create an upload container
    r = requests.post(f"{graph}/{ig_user}/media", timeout=60, data={
        "media_type": "REELS", "upload_type": "resumable", "caption": caption[:2200],
        "share_to_feed": "true", "access_token": token,
    })
    _check(r, "upload setup")
    container = r.json()
    cid = container["id"]
    upload_uri = container.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{ver}/{cid}"

    # 2) upload the video bytes
    log("Uploading to Instagram…")
    data = Path(video_path).read_bytes()
    r = requests.post(upload_uri, data=data, timeout=600, headers={
        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(data)),
    })
    _check(r, "video upload")

    # 3) wait for Instagram to process it
    for _ in range(90):  # up to ~15 minutes
        s = requests.get(f"{graph}/{cid}", timeout=30,
                         params={"fields": "status_code,status", "access_token": token}).json()
        code = s.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {s}")
        time.sleep(10)
    else:
        raise RuntimeError("Instagram took too long to process the video")

    # 4) publish
    r = requests.post(f"{graph}/{ig_user}/media_publish", timeout=60,
                      data={"creation_id": cid, "access_token": token})
    _check(r, "publish")
    media_id = r.json()["id"]
    link = requests.get(f"{graph}/{media_id}", timeout=30,
                        params={"fields": "permalink", "access_token": token}).json()
    return link.get("permalink", f"Instagram media id {media_id}")

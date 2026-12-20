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


def _upload_and_wait(graph: str, ig_user: str, token: str, caption: str, video_path: str | None = None,
                     video_url: str | None = None) -> str:
    """Creates a reel container (our file, or a public video URL), uploads, waits for processing → container id."""
    data = {"media_type": "REELS", "caption": caption[:2200], "share_to_feed": "true", "access_token": token}
    if video_url:
        data["video_url"] = video_url
    else:
        data["upload_type"] = "resumable"
    r = requests.post(f"{graph}/{ig_user}/media", timeout=60, data=data)
    _check(r, "upload setup")
    container = r.json()
    cid = container["id"]
    if not video_url:
        ver = graph.rsplit("/", 1)[-1]
        upload_uri = container.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{ver}/{cid}"
        log("Uploading to Instagram…")
        blob = Path(video_path).read_bytes()
        r = requests.post(upload_uri, data=blob, timeout=600, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(blob)),
        })
        _check(r, "video upload")
    for _ in range(90):  # up to ~15 minutes
        st = requests.get(f"{graph}/{cid}", timeout=30,
                          params={"fields": "status_code,status", "access_token": token}).json()
        code = st.get("status_code")
        if code == "FINISHED":
            return cid
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {st}")
        time.sleep(10)
    raise RuntimeError("Instagram took too long to process the video")


def _facebook_copy_url(meta: dict) -> str | None:
    """A public link to the same reel already posted on the Facebook Page (Instagram can fetch it)."""
    vid = meta.get("_facebook_video_id")
    token = os.environ.get("FB_PAGE_ACCESS_TOKEN", "").strip()
    page = os.environ.get("FB_PAGE_ID", "").strip()
    if not vid or not token:
        return None
    try:
        from .facebook import _page_token
        graph = f"https://graph.facebook.com/{CFG['posting']['instagram_api_version']}"
        token = _page_token(graph, page, token) if page else token
        r = requests.get(f"{graph}/{vid}", timeout=30, params={"fields": "source", "access_token": token})
        return r.json().get("source") if r.ok else None
    except Exception:
        return None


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

    cid, last = None, None
    for attempt in range(1, 4):            # Meta sometimes refuses an upload ("ProcessingFailedError"): retry fresh
        try:
            cid = _upload_and_wait(graph, ig_user, token, caption, video_path=video_path)
            break
        except RuntimeError as e:
            last = e
            log(f"Instagram attempt {attempt} failed ({str(e)[:160]})" + ("; trying again in 60 s" if attempt < 3 else ""))
            if attempt < 3:
                time.sleep(60)
    if cid is None:
        src = _facebook_copy_url(meta)
        if not src:
            raise last
        log("Instagram: giving it the copy already posted on Facebook instead")
        cid = _upload_and_wait(graph, ig_user, token, caption, video_url=src)

    # 4) publish
    r = requests.post(f"{graph}/{ig_user}/media_publish", timeout=60,
                      data={"creation_id": cid, "access_token": token})
    _check(r, "publish")
    media_id = r.json()["id"]
    link = requests.get(f"{graph}/{media_id}", timeout=30,
                        params={"fields": "permalink", "access_token": token}).json()
    return link.get("permalink", f"Instagram media id {media_id}")

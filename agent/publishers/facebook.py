"""Publishes the reel to your Facebook Page (Facebook Reels Publishing API)."""
import os
import time
from pathlib import Path

import requests

from ..config import CFG, log


def _status(graph: str, video_id: str, token: str) -> dict:
    return requests.get(f"{graph}/{video_id}", timeout=30,
                        params={"fields": "status", "access_token": token}).json().get("status", {})


def _check(r: requests.Response, step: str) -> None:
    """Raise with Meta's own error message (not just '403 Forbidden')."""
    if r.ok:
        return
    try:
        err = r.json().get("error", {})
        msg = err.get("error_user_msg") or err.get("message") or r.text[:300]
        code = (f" [code {err['code']}{'/' + str(err['error_subcode']) if err.get('error_subcode') else ''}]"
                if err.get("code") else "")
    except ValueError:
        msg, code = r.text[:300], ""
    raise RuntimeError(f"Facebook {step} failed ({r.status_code}){code}: {msg}")


def _page_token(graph: str, page: str, token: str) -> str:
    """Only a Page token can post reels. If the secret holds a (system) user token, swap it for the
    Page's own token; if it's already a Page token, keep it."""
    try:
        r = requests.get(f"{graph}/{page}", timeout=30, params={"fields": "access_token", "access_token": token})
        page_token = r.json().get("access_token") if r.ok else None
    except (requests.RequestException, ValueError):
        page_token = None
    if page_token and page_token != token:
        log("Facebook: using the Page token (the secret holds a user token)")
        return page_token
    return token


def post(video_path: str, meta: dict) -> str:
    ver = CFG["posting"]["instagram_api_version"]  # same Meta Graph API version
    token = os.environ.get("FB_PAGE_ACCESS_TOKEN", "").strip()
    page = os.environ.get("FB_PAGE_ID", "").strip()
    if not page or not os.environ.get("FB_PAGE_ACCESS_TOKEN", "").strip():
        raise RuntimeError("FB_PAGE_ID / FB_PAGE_ACCESS_TOKEN secret is missing or empty: add both in "
                           "GitHub → Settings → Secrets and variables → Actions")
    graph = f"https://graph.facebook.com/{ver}"
    token = _page_token(graph, page, token)

    # 1) start an upload session
    r = requests.post(f"{graph}/{page}/video_reels", timeout=60,
                      data={"upload_phase": "start", "access_token": token})
    _check(r, "upload setup")
    video_id = r.json()["video_id"]

    # 2) upload the video bytes
    log("Uploading to Facebook…")
    data = Path(video_path).read_bytes()
    r = requests.post(f"https://rupload.facebook.com/video-upload/{ver}/{video_id}", data=data,
                      timeout=600, headers={"Authorization": f"OAuth {token}", "offset": "0",
                                            "file_size": str(len(data))})
    _check(r, "video upload")

    # 3) publish with title, description and hashtags (max 5)
    tags = " ".join("#" + h for h in meta["facebook_hashtags"][:5])
    r = requests.post(f"{graph}/{page}/video_reels", timeout=60, data={
        "access_token": token, "video_id": video_id, "upload_phase": "finish",
        "video_state": "PUBLISHED", "title": meta["facebook_title"][:100],
        "description": f"{meta['facebook_description'][:2000]}\n\n{tags}",
    })
    _check(r, "publish")

    # 4) wait until Facebook says it's live
    for _ in range(60):  # up to ~10 minutes
        st = _status(graph, video_id, token)
        for phase in ("uploading_phase", "processing_phase", "publishing_phase"):
            if (st.get(phase) or {}).get("status") == "error":
                raise RuntimeError(f"Facebook {phase} failed: {st[phase]}")
        if (st.get("publishing_phase") or {}).get("status") == "complete":
            break
        time.sleep(10)
    return f"https://www.facebook.com/reel/{video_id}"

"""Uploads the reel to YouTube as a Short (YouTube Data API v3)."""
import os

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from ..config import CFG, log

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def _fit_tags(tags: list[str]) -> list[str]:
    """YouTube allows about 500 characters of tags in total."""
    out, total = [], 0
    for t in tags:
        t = t.strip().lstrip("#")
        if t and t not in out and total + len(t) + 3 <= 480:
            out.append(t)
            total += len(t) + 3
    return out


def post(video_path: str, meta: dict) -> str:
    creds = Credentials(
        None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        scopes=SCOPES,
    )
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    p = CFG["posting"]
    title = meta["youtube_title"]
    if "#shorts" not in title.lower():
        title = f"{title} #Shorts"
    hashtags = " ".join("#" + h for h in meta["youtube_hashtags"])
    description = meta["youtube_description"]
    if meta.get("sources"):
        description += "\n\nSources:\n" + "\n".join(meta["sources"])
    description += "\n\n" + hashtags + " #Shorts"

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": _fit_tags(meta.get("youtube_tags", []) + meta["youtube_hashtags"]),
            "categoryId": p["youtube_category_id"],
        },
        "status": {
            "privacyStatus": p["youtube_privacy"],
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": bool(p.get("disclose_ai", True)),
        },
    }
    log("Uploading to YouTube…")
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(video_path, mimetype="video/mp4",
                                                        chunksize=-1, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    return f"https://youtube.com/shorts/{resp['id']}"

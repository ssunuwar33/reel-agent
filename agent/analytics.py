"""Collects performance + audience data from YouTube and Facebook for the weekly strategy review."""
import os
from datetime import date, timedelta

import requests

from . import memory
from .config import CFG, log

YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
             "https://www.googleapis.com/auth/youtube.readonly",
             "https://www.googleapis.com/auth/yt-analytics.readonly"]


def _yt_creds():
    from google.oauth2.credentials import Credentials
    return Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN"],
                       token_uri="https://oauth2.googleapis.com/token",
                       client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"],
                       scopes=YT_SCOPES)


def _rows(resp) -> list[dict]:
    cols = [h["name"] for h in resp.get("columnHeaders", [])]
    return [dict(zip(cols, r)) for r in resp.get("rows", [])]


def _iso_seconds(d: str) -> float:
    """'PT1M5S' → 65.0"""
    import re
    m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?", d or "")
    if not m:
        return 0.0
    h, mi, s = (float(x) if x else 0.0 for x in m.groups())
    return h * 3600 + mi * 60 + s


def retention(yta, posts: list[dict], durations: dict, q: dict, min_age_days: int = 3) -> list[dict]:
    """Where viewers leave: for each recent reel, the share still watching at seconds 1-4 (YouTube's audience
    retention curve: audienceWatchRatio by elapsedVideoTimeRatio). Reels younger than ~3 days or with too
    few views have no curve yet and are skipped."""
    out = []
    cutoff = (date.today() - timedelta(days=min_age_days)).isoformat()
    for h in posts:
        vid, dur = h.get("youtube_id"), durations.get(h.get("youtube_id"), 0.0)
        if not vid or dur <= 0 or (h.get("date") or "9999") > cutoff:
            continue
        try:
            rows = _rows(yta.reports().query(**q, metrics="audienceWatchRatio", dimensions="elapsedVideoTimeRatio",
                                             filters=f"video=={vid}").execute())
        except Exception:
            continue
        pts = sorted((float(r["elapsedVideoTimeRatio"]), float(r["audienceWatchRatio"])) for r in rows
                     if r.get("audienceWatchRatio") is not None)
        if len(pts) < 10:
            continue

        def at(sec):
            x = sec / dur
            return round(min(pts, key=lambda p: abs(p[0] - x))[1], 3)
        out.append({"slot": h.get("slot"), "topic": h.get("topic"), "date": h.get("date"), "seconds": round(dur),
                    "start": round(pts[0][1], 3), "at_1s": at(1), "at_2s": at(2), "at_3s": at(3), "at_4s": at(4),
                    "at_end": round(pts[-1][1], 3)})
    return out


def youtube(days: int = 28) -> dict:
    from googleapiclient.discovery import build
    creds = _yt_creds()
    yta = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    end, start = date.today(), date.today() - timedelta(days=days)
    q = dict(ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat())
    out = {"period": f"{start} to {end}"}

    def safe(name, fn):
        try:
            out[name] = fn()
        except Exception as e:  # missing scope, too little data, etc.
            out[name] = f"unavailable: {str(e)[:200]}"

    safe("views_by_country", lambda: _rows(yta.reports().query(
        **q, metrics="views,estimatedMinutesWatched,averageViewPercentage", dimensions="country",
        sort="-views", maxResults=25).execute()))
    safe("age_gender", lambda: _rows(yta.reports().query(
        **q, metrics="viewerPercentage", dimensions="ageGroup,gender").execute()))
    safe("views_by_weekday", lambda: _rows(yta.reports().query(
        **q, metrics="views", dimensions="day").execute()))

    # per-reel results for reels the agent posted
    posts = [h for h in memory.load()[-60:] if h.get("youtube_id")]
    per_video = []
    if posts:
        durations = {}
        try:
            ids = ",".join(h["youtube_id"] for h in posts[-50:])
            items = yt.videos().list(part="statistics,contentDetails", id=ids).execute().get("items", [])
            stats = {v["id"]: v["statistics"] for v in items}
            durations = {v["id"]: _iso_seconds(v.get("contentDetails", {}).get("duration", "")) for v in items}
        except Exception as e:
            stats = {}
            log(f"YouTube stats unavailable: {e}")
        safe("retention_first_seconds", lambda: retention(yta, posts[-25:], durations, q))
        for h in posts[-50:]:
            row = {"slot": h.get("slot"), "topic": h.get("topic"), "format": h.get("format"),
                   "posted_utc": h.get("posted_utc"),
                   "stats": stats.get(h["youtube_id"], {})}
            try:
                row["top_countries"] = _rows(yta.reports().query(
                    **q, metrics="views,averageViewPercentage", dimensions="country",
                    filters=f"video=={h['youtube_id']}", sort="-views", maxResults=5).execute())
            except Exception:
                pass
            per_video.append(row)
    out["our_reels"] = per_video
    return out


def facebook() -> dict:
    token, ver = os.environ["FB_PAGE_ACCESS_TOKEN"].strip(), CFG["posting"]["instagram_api_version"]
    if os.environ.get("FB_PAGE_ID", "").strip():  # insights need the Page token too
        from .publishers.facebook import _page_token
        token = _page_token(f"https://graph.facebook.com/{ver}", os.environ["FB_PAGE_ID"].strip(), token)
    out = []
    for h in [h for h in memory.load()[-60:] if h.get("facebook_id")][-40:]:
        row = {"slot": h.get("slot"), "topic": h.get("topic"), "posted_utc": h.get("posted_utc")}
        try:
            r = requests.get(f"https://graph.facebook.com/{ver}/{h['facebook_id']}/video_insights",
                             params={"access_token": token}, timeout=30).json()
            row["insights"] = {m.get("name"): (m.get("values") or [{}])[0].get("value") for m in r.get("data", [])}
            if "error" in r:
                row["insights"] = f"unavailable: {r['error'].get('message', '')[:150]}"
        except Exception as e:
            row["insights"] = f"unavailable: {str(e)[:150]}"
        out.append(row)
    return {"our_reels": out}


def collect() -> dict:
    data = {}
    for name, fn, needed in (("youtube", youtube, "YT_REFRESH_TOKEN"), ("facebook", facebook, "FB_PAGE_ACCESS_TOKEN")):
        if not os.environ.get(needed):
            data[name] = "not connected"
            continue
        try:
            log(f"Collecting {name} analytics…")
            data[name] = fn()
        except Exception as e:
            data[name] = f"unavailable: {str(e)[:300]}"
    return data

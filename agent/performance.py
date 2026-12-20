"""What did well and what flopped: views of the channel's recent reels, straight from YouTube (no AI cost).

Used every time a topic is chosen, so the agents lean towards what really works with viewers.
"""
from datetime import datetime, timezone

from . import memory
from .config import log


def recent_results(n: int = 20) -> list[dict]:
    """→ [{"title", "topic", "format", "views", "likes", "days", "per_day"}] for the last n posted reels."""
    posts = [h for h in memory.load() if h.get("youtube_id")][-n:]
    if not posts:
        return []
    try:
        from googleapiclient.discovery import build
        from .analytics import _yt_creds
        yt = build("youtube", "v3", credentials=_yt_creds(), cache_discovery=False)
        items = yt.videos().list(part="statistics,snippet", id=",".join(h["youtube_id"] for h in posts)).execute()
        stats = {v["id"]: (v.get("statistics") or {}, v.get("snippet") or {}) for v in items.get("items", [])}
    except Exception as e:
        log(f"Recent results unavailable ({str(e)[:120]})")
        return []
    now = datetime.now(timezone.utc)
    out = []
    for h in posts:
        st, sn = stats.get(h["youtube_id"], ({}, {}))
        if not st:
            continue
        try:
            pub = datetime.fromisoformat(str(sn.get("publishedAt", "")).replace("Z", "+00:00"))
            days = max(0.5, (now - pub).total_seconds() / 86400)
        except ValueError:
            days = 1.0
        views = int(st.get("viewCount", 0))
        out.append({"title": sn.get("title") or h.get("title", ""), "topic": h.get("topic", ""),
                    "format": h.get("format", ""), "views": views, "likes": int(st.get("likeCount", 0)),
                    "days": round(days, 1), "per_day": round(views / days, 1)})
    return out


def summary(n: int = 20) -> str:
    """Plain text for the topic choice: the best and worst recent reels (fairly compared: views per day)."""
    res = [r for r in recent_results(n) if r["days"] >= 1]
    if len(res) < 4:
        return ""
    res.sort(key=lambda r: r["per_day"], reverse=True)
    k = max(2, len(res) // 4)

    def line(r):
        return f'- "{r["title"]}" ({r["topic"][:60]}): {r["views"]} views in {r["days"]:g} days'
    return ("OUR OWN RESULTS (YouTube, last reels; lean towards what did well, away from what flopped):\n"
            "DID WELL:\n" + "\n".join(line(r) for r in res[:k])
            + "\nFLOPPED:\n" + "\n".join(line(r) for r in res[-k:]))

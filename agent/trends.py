"""Free trend feed (no API keys, no AI search needed).

Collects what's hot right now for a region from:
  • Google News RSS (top + science + technology) for the region's countries
  • Wikipedia's most-read English articles (yesterday)
  • YouTube's most-popular chart per country (uses your existing YouTube login, if set)
  • YouTube's MOST-VIEWED SHORTS of the last 7 days per country, across topic worlds (with view counts)
  • Google Trends: today's top searches per country
The AI then picks a topic from this list, so research stays free even without AI web search.
"""
import json
import os
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

from .config import CFG, log

TR = CFG.get("trends", {}) or {}
# what Shorts people watch most this week, searched per topic world (each search costs 100 of the 10,000
# daily YouTube units; results are cached per region per day so remakes don't search again)
YT_QUERIES = TR.get("youtube_queries", ["did you know", "history facts", "psychology facts", "life hack"])
CACHE = Path(os.environ.get("REEL_ASSET_CACHE", Path.home() / ".cache" / "reel-agent-assets")) / "trends"

UA = {"User-Agent": "Mozilla/5.0 (reel-agent trend reader)"}
# Google News English editions that exist for our countries (others fall back to the nearest one)
NEWS_EDITIONS = {"IN": "IN", "PK": "PK", "BD": "BD", "NP": "IN", "BT": "IN",
                 "AE": "AE", "SA": "SA", "QA": "AE", "KW": "AE", "OM": "AE", "BH": "AE",
                 "GB": "GB", "IE": "IE", "DE": "DE", "FR": "FR", "NL": "NL", "SE": "SE", "ES": "ES", "IT": "IT",
                 "US": "US"}
SECTIONS = ["", "/headlines/section/topic/SCIENCE", "/headlines/section/topic/TECHNOLOGY"]


def _google_news(edition: str, per_feed: int = 8) -> list[str]:
    out = []
    for sec in SECTIONS:
        url = f"https://news.google.com/rss{sec}?hl=en-{edition}&gl={edition}&ceid={edition}:en"
        try:
            r = requests.get(url, headers=UA, timeout=20)
            r.raise_for_status()
            items = ET.fromstring(r.content).findall(".//item")[:per_feed]
            label = sec.rsplit("/", 1)[-1].lower() or "top"
            out += [f"[news {edition} {label}] {i.findtext('title', '').strip()}" for i in items]
        except Exception as e:
            log(f"News feed {edition}{sec or ' top'} unavailable: {str(e)[:80]}")
    return out


def _wikipedia(n: int = 25) -> list[str]:
    d = date.today() - timedelta(days=1)
    url = f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/{d:%Y/%m/%d}"
    try:
        r = requests.get(url, headers=UA, timeout=20)
        r.raise_for_status()
        arts = r.json()["items"][0]["articles"]
        skip = ("Main_Page", "Special:", "Wikipedia:", "Portal:", "File:", "Help:")
        names = [a["article"].replace("_", " ") for a in arts if not a["article"].startswith(skip)]
        return [f"[wikipedia most-read] {t}" for t in names[:n]]
    except Exception as e:
        log(f"Wikipedia trends unavailable: {str(e)[:80]}")
        return []


def _youtube(countries: list[str], per_country: int = 8) -> list[str]:
    if not os.environ.get("YT_REFRESH_TOKEN"):
        return []
    out = []
    try:
        from googleapiclient.discovery import build
        from .analytics import _yt_creds
        yt = build("youtube", "v3", credentials=_yt_creds(), cache_discovery=False)
        for c in countries[:4]:
            try:
                items = yt.videos().list(part="snippet", chart="mostPopular", regionCode=c,
                                         maxResults=per_country).execute().get("items", [])
                out += [f"[youtube {c} popular] {v['snippet']['title']}" for v in items]
            except Exception:
                pass
    except Exception as e:
        log(f"YouTube trends unavailable: {str(e)[:80]}")
    return out


def _fmt_views(n: int) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1e3 else str(n)


def _yt_top_shorts(countries: list[str], per_query: int = 8) -> list[str]:
    """The most-viewed Shorts of the last 7 days in the region, for a few topic-world searches."""
    if not os.environ.get("YT_REFRESH_TOKEN") or not TR.get("youtube_top_shorts", True):
        return []
    c = (countries or ["US"])[0]
    cache = CACHE / f"shorts_{c}_{date.today():%Y%m%d}.json"
    try:
        if cache.exists():
            return json.loads(cache.read_text())
    except (OSError, ValueError):
        pass
    out = []
    try:
        from googleapiclient.discovery import build
        from .analytics import _yt_creds
        yt = build("youtube", "v3", credentials=_yt_creds(), cache_discovery=False)
        since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for q in YT_QUERIES[:6]:
            try:
                items = yt.search().list(part="snippet", q=q, type="video", videoDuration="short", order="viewCount",
                                         publishedAfter=since, regionCode=c, relevanceLanguage="en",
                                         maxResults=per_query).execute().get("items", [])
                ids = [i["id"]["videoId"] for i in items if i.get("id", {}).get("videoId")]
                if not ids:
                    continue
                stats = yt.videos().list(part="statistics,snippet", id=",".join(ids)).execute().get("items", [])
                for v in sorted(stats, key=lambda v: -int(v["statistics"].get("viewCount", 0))):
                    n = int(v["statistics"].get("viewCount", 0))
                    out.append(f"[youtube {c} top shorts this week · '{q}' · {_fmt_views(n)} views] {v['snippet']['title']}")
            except Exception as e:
                log(f"YouTube Shorts search '{q}' failed: {str(e)[:100]}")
    except Exception as e:
        log(f"YouTube Shorts trends unavailable: {str(e)[:100]}")
    if out:
        try:
            CACHE.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(out))
        except OSError:
            pass
    return out


def _google_trends(countries: list[str], n: int = 15) -> list[str]:
    """Today's top Google searches per country (free RSS)."""
    out = []
    for c in (countries or ["US"])[:2]:
        try:
            r = requests.get(f"https://trends.google.com/trending/rss?geo={c}", headers=UA, timeout=15)
            r.raise_for_status()
            root = ET.fromstring(r.content)
            ns = {"ht": "https://trends.google.com/trending/rss"}
            for it in root.iter("item"):
                t = (it.findtext("title") or "").strip()
                traffic = (it.findtext("ht:approx_traffic", namespaces=ns) or "").strip()
                if t:
                    out.append(f"[google trends {c}{' · ' + traffic + ' searches' if traffic else ''}] {t}")
                if len(out) >= n * (1 + (countries or ['US']).index(c)):
                    break
        except Exception as e:
            log(f"Google Trends {c} unavailable: {str(e)[:80]}")
    return out


def gather(region: dict | None) -> str:
    countries = (region or {}).get("countries") or ["US", "GB", "IN"]
    editions = []
    for c in countries:
        e = NEWS_EDITIONS.get(c)
        if e and e not in editions:
            editions.append(e)
    lines = []
    for e in editions[:4]:
        lines += _google_news(e)
    top_shorts = _yt_top_shorts(countries)
    lines = top_shorts + _google_trends(countries) + lines   # what people WATCH and SEARCH first
    lines += _wikipedia()
    lines += _youtube(countries)
    seen, uniq = set(), []
    for line in lines:
        key = line.split("] ", 1)[-1].lower()[:80]
        if key not in seen:
            seen.add(key)
            uniq.append(line)
    log(f"Free trend feed: {len(uniq)} headlines/signals collected ({len(top_shorts)} most-viewed Shorts this week)")
    return "\n".join(uniq[:200])

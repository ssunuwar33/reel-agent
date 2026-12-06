"""Free trend feed (no API keys, no AI search needed).

Collects what's hot right now for a region from:
  • Google News RSS (top + science + technology) for the region's countries
  • Wikipedia's most-read English articles (yesterday)
  • YouTube's most-popular chart per country (uses your existing YouTube login, if set)
The AI then picks a topic from this list, so research stays free even without AI web search.
"""
import os
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import requests

from .config import log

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
    lines += _wikipedia()
    lines += _youtube(countries)
    seen, uniq = set(), []
    for line in lines:
        key = line.split("] ", 1)[-1].lower()[:80]
        if key not in seen:
            seen.add(key)
            uniq.append(line)
    log(f"Free trend feed: {len(uniq)} headlines/signals collected")
    return "\n".join(uniq[:160])

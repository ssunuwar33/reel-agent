"""Checks the research's key facts against their own source pages.

For each fact the source page is fetched, the passages that mention the fact's key words and numbers are cut
out, and Claude says whether the page actually supports the fact. Facts a page contradicts, or that a
readable page doesn't support, are dropped. Facts whose page can't be opened or read properly (blocked,
paywalled, cut off, only menus) are kept but marked "unverified", and the writer is told not to use their
exact numbers. A topic is only dropped when nothing is confirmed AND a source contradicts it (or no fact is left).
"""
import html
import re

import requests

from .config import CFG, log
from .llm import ask_json

try:
    from .llm import set_step
except ImportError:
    def set_step(_name):
        pass

F = CFG.get("fact_check", {})
UA = {"User-Agent": "Mozilla/5.0 (compatible; reel-agent fact check; +https://github.com/ssunuwar33/reel-agent)"}
STOP = set("the a an and or of to in on at for with from by is are was were be been this that these those it its "
           "as into than then so such can may will would about over under more most less very just".split())

SYSTEM = """You are a careful fact-checker. You only judge whether the given page text supports a claim; you
never use your own knowledge to fill gaps."""


def _page_text(url: str) -> str | None:
    try:
        r = requests.get(url, headers=UA, timeout=15)
        if r.status_code >= 400 or "html" not in r.headers.get("content-type", "html"):
            return None
        t = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", r.text)
        t = html.unescape(re.sub(r"<[^>]+>", " ", t))
        return re.sub(r"\s+", " ", t).strip() or None
    except requests.RequestException:
        return None


def _snippets(text: str, fact: str, limit: int = 3200) -> str:
    """The parts of the page that mention the fact's numbers and key words."""
    nums = re.findall(r"\d[\d.,]*", fact)
    words = [w for w in re.findall(r"[A-Za-z]{4,}", fact.lower()) if w not in STOP][:8]
    keys = [re.escape(n) for n in nums] + [re.escape(w) for w in words]
    if not keys:
        return text[:limit]
    hits = []
    for m in re.finditer("|".join(keys), text, re.I):
        hits.append((max(0, m.start() - 450), m.end() + 450))
    merged = []
    for a, b in sorted(hits):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    # passages with more distinct key matches first
    def score(span):
        s = text[span[0]:span[1]].lower()
        return sum(1 for k in nums + words if k.lower() in s)
    out, total = [], 0
    for a, b in sorted(merged, key=score, reverse=True):
        piece = text[a:b]
        if total + len(piece) > limit:
            break
        out.append("…" + piece + "…")
        total += len(piece)
    return "\n".join(out) or text[:limit]


def verify(topic: dict) -> dict:
    """Checks topic["key_facts"] in place → the topic with only supported (or unreachable, marked) facts."""
    facts = [f for f in (topic.get("key_facts") or []) if isinstance(f, dict) and f.get("fact")]
    if not facts or not F.get("enabled", True):
        return topic
    pages: dict[str, str | None] = {}
    items, unreachable = [], []
    for k, f in enumerate(facts):
        url = str(f.get("source") or "").strip()
        if not url.startswith("http"):
            unreachable.append(k)
            continue
        if url not in pages:
            pages[url] = _page_text(url)
        if not pages[url] or len(pages[url]) < 600:     # blocked, empty or a script-only page
            unreachable.append(k)
            continue
        items.append({"n": k + 1, "claim": f["fact"], "page": url, "page_text": _snippets(pages[url], f["fact"])})
    verdicts = {}
    if items:
        prompt = ("For each claim, read ONLY its page text and say whether the page supports it.\n"
                  "supported = the page states it (same numbers, maybe rounded or reworded, or in other words); "
                  "contradicted = the page clearly says something different; not_found = the page is readable and "
                  "on this subject but doesn't say it; unreadable = the text is cut off, only menus/cookie notices/"
                  "navigation, or too little to judge (NOT the claim's fault).\n\n"
                  + "\n\n".join(f"#{it['n']} CLAIM: {it['claim']}\nPAGE ({it['page']}):\n{it['page_text']}"
                                for it in items)
                  + '\n\nOUTPUT JSON ONLY: {"checks": [{"n": 1, "verdict": "supported|contradicted|not_found|unreadable", '
                    '"note": "short"}]}')
        try:
            set_step("factcheck")
            out = ask_json(SYSTEM, prompt, max_tokens=2000)
            for c in out.get("checks") or []:
                try:
                    verdicts[int(c["n"]) - 1] = (str(c.get("verdict", "")).lower(), str(c.get("note", ""))[:150])
                except (KeyError, TypeError, ValueError):
                    pass
        except Exception as e:
            log(f"Fact check couldn't run ({str(e)[:150]}); keeping the facts as unverified")
            unreachable += [it["n"] - 1 for it in items]
    kept, dropped = [], []
    for k, f in enumerate(facts):
        v, note = verdicts.get(k, ("", ""))
        if k in unreachable or not v or v == "unreadable":
            kept.append(dict(f, verified=False))
        elif v == "supported":
            kept.append(dict(f, verified=True))
        else:
            dropped.append(f"{f['fact'][:80]} ({v}{': ' + note if note else ''})")
    n_ok = sum(1 for f in kept if f.get("verified"))
    log(f"Fact check: {n_ok} confirmed by their source, {len(kept) - n_ok} source not reachable, {len(dropped)} dropped"
        + (f" — dropped: {'; '.join(dropped)[:400]}" if dropped else ""))
    topic["key_facts"] = kept
    contradicted = any("(contradicted" in d for d in dropped)
    if n_ok == 0 and (contradicted or not kept) and dropped and F.get("require_one_confirmed", True):
        from .writer import SkipReel
        raise SkipReel("None of the topic's key facts were backed by their own sources", topic.get("topic", ""))
    return topic

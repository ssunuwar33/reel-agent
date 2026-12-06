"""Step 1 — deep web research: what is trending right now, and which topic should we make?"""
from datetime import date

from . import memory
from .llm import ask_json
from .config import CFG, log

SYSTEM = """You are a viral short-form video researcher for Instagram Reels and YouTube Shorts.
You search the live web thoroughly before deciding anything. You only trust facts you can
back with a reliable source (science journals, NASA, universities, major news, Wikipedia
for basics). You never invent trends or facts."""


def _region_block(region: dict | None) -> str:
    if not region:
        return ""
    events = "\n".join(f"- {e.get('date')}: {e.get('event')} (idea: {e.get('angle')})"
                       for e in region.get("upcoming_events", [])) or "(none listed — search for them)"
    return f"""
TARGET REGION FOR THIS REEL: {region['name']} ({', '.join(region['countries'])})
AUDIENCE: {region.get('audience')}
THEMES THAT WORK HERE: {', '.join(region.get('themes', []))}
UPCOMING LOCAL MOMENTS:
{events}
STRATEGY LEARNINGS: {'; '.join(region.get('learnings', [])) or '(none yet)'}
NEVER TOUCH: {'; '.join(region.get('avoid_topics', []))}

Focus your trend research on what people in THESE countries are searching, watching and
talking about right now (local news sites, local Reddit/X, YouTube trending in those countries,
Google Trends for those countries). The topic must make sense to an English-speaking viewer there.
"""


def find_topic(region: dict | None = None, exclude: list[str] | None = None) -> dict:
    past = memory.recent_topics() + (exclude or [])
    past_txt = "\n".join(f"- {t}" for t in past) or "(none yet)"
    prompt = f"""Today is {date.today():%A %d %B %Y}.

CHANNEL NICHE:
{CFG['niche']}
{_region_block(region)}
YOUR JOB:
1. Search the web deeply for what is trending RIGHT NOW (last 7 days) across TikTok,
   Instagram Reels, YouTube Shorts, X/Twitter, Reddit (r/todayilearned, r/science,
   r/interestingasfuck, r/explainlikeimfive), Google Trends and the news.
2. Collect at least 6 candidate topics that fit the niche. Prefer topics that mix a
   current trend with a "how does that actually work?" or "wait, that's true?!" angle.
3. Score each candidate 1-10 for: curiosity gap, shareability, freshness, visual
   potential (easy to show with stock footage), and fact-checkability.
4. Pick the single best one. It must NOT repeat or closely resemble these past topics:
{past_txt}
5. For the winner, verify 4-7 key facts (search if you can), each with a source URL. Only include
   facts you are highly confident are true; prefer well-established science over breaking claims.

Return JSON with exactly these keys:
{{
  "topic": "short topic name",
  "angle": "the specific hook-worthy angle for a 45-60s reel",
  "why_now": "why this is trending / timely right now",
  "audience_question": "the question viewers will have in their head",
  "local_hook": "how this connects to the target region's viewers (places, life, events), or empty",
  "key_facts": [{{"fact": "...", "source": "https://..."}}],
  "candidates": [{{"topic": "...", "score": 0, "reason": "..."}}]
}}"""
    from .trends import gather
    prompt = prompt.replace("YOUR JOB:", f"""LIVE TREND SIGNALS COLLECTED A FEW MINUTES AGO (news headlines, Wikipedia
most-read, YouTube popular). Use them as your main evidence of what is trending now:
{gather(region) or "(feed unavailable)"}

YOUR JOB:""", 1)
    log("Researching trends…")
    result = ask_json(SYSTEM, prompt, web_search=True, max_tokens=12000)
    log(f"Topic chosen: {result['topic']} — {result['angle']}")
    return result

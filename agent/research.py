"""Step 1 — deep web research: what is trending right now, and which topic should we make?"""
import os
from datetime import date

from . import memory
from .llm import ask_json, set_step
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
    hint = os.environ.get("TOPIC_HINT", "").strip()[:200]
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
   ALSO include at least 2 candidates of each of these kinds (they can be evergreen, but tie
   them to something current or local when you can):
   - "How X works": the mechanism behind an everyday thing or a thing in the news
     (how a lock opens, how a plane stays up, how a dam holds water, how UPI payments work).
   - "How to do X": a clever trick or method shown step by step, where the obvious way fails
     (how blocks balance past a table's edge, how to open a jar that's stuck, how to cool a
     drink in 2 minutes). Only safe, legal, easy-to-show things; no medical or money advice.
3. Score each candidate 1-10 for: curiosity gap, shareability, freshness, visual
   potential (easy to show as a 3D animation), and fact-checkability.
{('0. THE OWNER CHOSE THE TOPIC FOR THIS RUN: "' + hint + '". Make that the winner (find its best angle and '
   'verify its facts); skip steps 1-4.' + chr(10)) if hint else ''}4. Pick the single best one. It must NOT repeat or closely resemble these past topics:
{past_txt}
5. For the winner, verify 4-7 key facts (search if you can), each with a source URL. Only include
   facts you are highly confident are true; prefer well-established science over breaking claims.
6. THE ANGLE IS ONE IDEA that a normal 12-year-old gets after one watch, with an everyday comparison
   ("a fridge is like a sponge that soaks up heat inside and is squeezed out at the back"). Never stack
   ideas ("why it's not violet + 3 reasons + the sunset"), never add a myth-busting detour, a study or a
   year unless that IS the story. If the topic was covered before, choose a different single idea, not
   a pile of extra twists. Keep facts about that one idea only.

Return JSON with exactly these keys:
{{
  "topic": "short topic name",
  "angle": "ONE simple idea for a 30-40s reel, with its everyday comparison",
  "format": "fact | how_it_works | how_to",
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
    set_step("research")
    result = ask_json(SYSTEM, prompt, web_search=True, max_tokens=12000)
    log(f"Topic chosen ({result.get('format', 'fact')}): {result['topic']} — {result['angle']}")
    return result

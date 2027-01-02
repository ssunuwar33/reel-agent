"""Step 1 — deep web research: what is trending right now, and which topic should we make?"""
import os
from datetime import date

from . import memory
from .llm import ask_json, set_step
from .config import CFG, log

SYSTEM = """You are a viral short-form video researcher for Instagram Reels and YouTube Shorts.
You search the live web thoroughly before deciding anything. You only trust facts you can
back with a reliable source (universities, museums, encyclopedias, official bodies, science
journals, major news, Wikipedia for basics). You never invent trends or facts."""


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

Look at what people in THESE countries are watching and talking about right now (YouTube and
Shorts trending there, Reddit, everyday seasonal life). The topic must work for ANY English-speaking
viewer scrolling Shorts, not only locals.
"""


WATCH_SYSTEM = """You are a trend analyst for YouTube Shorts, Instagram Reels and TikTok. You search the live web
and report only what you actually found, with the link where you found it. You never guess."""


def watching(region: dict | None) -> str:
    """A dedicated web-search step: what are people in the region watching and searching most right now?"""
    countries = ", ".join((region or {}).get("countries") or ["US", "GB"])
    prompt = f"""Today is {date.today():%A %d %B %Y}. Target viewers: {(region or {}).get('name', 'UK and US')} ({countries}).

Use WEB SEARCH now — at least 6 different searches — to find what people there are WATCHING and SEARCHING most
this week. Search for things like: most viewed YouTube Shorts this week, trending TikTok topics this week,
viral Reels this week, Google Trends today for these countries, Reddit's top posts this week in
r/todayilearned, r/interestingasfuck, r/Damnthatsinteresting and r/explainlikeimfive, trending "did you know"
facts, and what is in the news that everyone is talking about (sport, films, shows, weather, holidays, tech
launches). Cover MANY kinds of topics, not only science: history, psychology, food & culture, sport, places,
animals, design, money, tech, everyday life.

Then list the 15-25 strongest signals of what people are watching and talking about, newest and biggest
first. Skip politics, religion debates, tragedies and gossip about real people.
OUTPUT JSON ONLY: {{"signals": [{{"what": "short description", "kind": "short|reel|tiktok|search|reddit|news",
"evidence": "the view count, upvotes or search volume you saw, if any", "source": "https://..."}}],
"searches_run": 0}}"""
    try:
        set_step("watching")
        out = ask_json(WATCH_SYSTEM, prompt, web_search=True, max_tokens=6000)
    except Exception as e:
        log(f"What-people-watch search failed ({str(e)[:150]})")
        return ""
    sig = [s for s in (out.get("signals") or []) if isinstance(s, dict) and s.get("what")]
    with_src = [s for s in sig if str(s.get("source", "")).startswith("http")]
    log(f"What people are watching: {len(sig)} signal(s), {len(with_src)} with a source link")
    return "\n".join(f"[web · {s.get('kind', '')}{' · ' + str(s['evidence']) if s.get('evidence') else ''}] "
                     f"{s['what']} ({s.get('source', '')})" for s in sig[:25])


def find_topic(region: dict | None = None, exclude: list[str] | None = None) -> dict:
    hint = os.environ.get("TOPIC_HINT", "").strip()[:200]
    try:
        from .performance import summary
        performance_txt = summary() if not hint else ""
    except Exception:
        performance_txt = ""
    past = memory.recent_topics() + (exclude or [])
    past_txt = "\n".join(f"- {t}" for t in past) or "(none yet)"
    prompt = f"""Today is {date.today():%A %d %B %Y}.

CHANNEL NICHE:
{CFG['niche']}
{_region_block(region)}
{performance_txt}
WHAT MAKES PEOPLE STOP SCROLLING (from our own results: practical everyday tricks did best; space, news
events and abstract topics did worst):
- Use PROVEN SHORTS FORMATS, not news: a trick that really works ("Open any stuck jar in 5 seconds"),
  "you've been doing X wrong", "what happens if…", an everyday mystery ("Why do onions make you cry?"),
  how an everyday thing is made or works. Things from the viewer's OWN life that surprise them or that
  they can use or try at home. Only safe, legal things; no medical or money advice.
- News, holidays and sky events are at most a HOOK into such a topic, never the topic itself.
TOPIC WORLDS — science is only ONE of them. Great reels come from all of these:
  everyday science & tricks · the hidden story behind everyday things (why zips say YKK, why pencils are
  yellow) · psychology & human behaviour (why we pick the second-cheapest wine, why yawns spread) ·
  history that shaped daily life (why we shake hands, where the weekend came from) · words & names (why
  it's called a "hamburger") · design & how things are made (why manhole covers are round) · food &
  culture around the world · places & geography (the country with no rivers) · animals & nature · sport
  (why golf balls have dimples, odd rules) · money in everyday life, explained not advised (why prices
  end in .99) · tech you use daily (why your phone says 1% for ages) · myths vs facts.
  Never: politics, religion debates, tragedies, gossip about real people, medical or money ADVICE.
YOUR JOB:
1. Look at what is popular right now (YouTube/Shorts trending in the target countries, Reddit
   r/todayilearned, r/lifehacks, r/interestingasfuck, r/explainlikeimfive, seasonal everyday life).
2. Come up with EXACTLY 5 candidate topics in the formats above, from at least 3 DIFFERENT topic worlds
   (at most 2 about science) and at least 3 different formats.
   For each give a clear title idea that says what the viewer gets ("Put salt on ice and watch this"),
   its main real object, and 2-3 key facts with a source URL each.
   "model_search" is what a 3D artist would buy in a model shop: the plain WHOLE object, 1-2 words. States and
   effects (frost, slush, cracks, steam, tangles, fire) are added later in Blender, so leave them out:
   a frosted windshield → ["car", "sedan"]; soda turning to slush → ["soda bottle", "soda can"]; tangled
   Christmas lights → ["string lights", "fairy lights"]; ice cracking in a drink → ["ice cube", "glass of ice"].
3. Pick your favourite as "topic" below, but the 5 candidates are judged again by a separate scorer.
{('0. THE OWNER CHOSE THE TOPIC FOR THIS RUN: "' + hint + '". Make that the winner (find its best angle and '
   'verify its facts); skip steps 1-4.' + chr(10)) if hint else ''}4. Pick the single best one. It must NOT repeat or closely resemble these past topics:
{past_txt}
5. For the winner, verify 4-7 key facts (search if you can), each with a source URL. Only include
   facts you are highly confident are true; prefer well-established facts over breaking claims.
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
  "candidates": [{{"topic": "...", "angle": "one simple idea + everyday comparison", "format": "trick | doing_it_wrong |
                  what_if | everyday_mystery | how_its_made | how_it_works | hidden_story | why_we_do_it |
                  origin | myth_vs_fact", "world": "which topic world", "evidence": "which watched/searched thing above it rides",
                  "title_idea": "...",
                  "main_object": "the one real thing the video must show (a short description)",
                  "model_search": ["the WHOLE base object as a 3D-model search word, 1-2 words", "1-2 alternatives"],
                  "why_stop": "why a scroller stops",
                  "key_facts": [{{"fact": "...", "source": "https://..."}}]}}]
}}"""
    from .trends import gather
    web = watching(region) if not hint else ""
    prompt = prompt.replace("YOUR JOB:", f"""WHAT PEOPLE ARE WATCHING RIGHT NOW — your main evidence. Lines marked "top shorts
this week" are the most-viewed Shorts in the target country in the last 7 days (with view counts); "google
trends" are today's top searches; "web" lines come from a web search a few minutes ago:
{web}
{gather(region) or "(feed unavailable)"}

EVERY candidate must ride something in this evidence: a kind of Short that is pulling big views this week
(the same KIND of topic or hook, never a copy of someone's video), or a thing people are searching or talking
about now — put which one in its "evidence" field.

YOUR JOB:""", 1)
    log("Researching trends…")
    set_step("research")
    result = ask_json(SYSTEM, prompt, web_search=True, max_tokens=12000)
    if not hint:
        result = contest(result, region, performance_txt)
    log(f"Topic chosen ({result.get('format', 'fact')}): {result['topic']} — {result['angle']}")
    return result


SCORER = """You are a ruthless Shorts editor for a UK and US audience. You judge topic ideas only by whether a
normal person scrolling their phone would stop, watch to the end and share — not by how interesting they
are to experts."""


def _showable(obj: str) -> int:
    """How many free, no-credit 3D models exist for a candidate's main object (no AI, cached searches)."""
    try:
        from . import models3d
        qs = [obj] + ([obj.split()[-1]] if len(obj.split()) > 1 else [])
        n = len(models3d.search_nasa(qs, 3)) + len(models3d.search_polyhaven(qs, 3))
        if models3d._token():
            n += len(models3d.search(qs, 9))
        return n
    except Exception:
        return -1


def contest(result: dict, region: dict | None, performance_txt: str) -> dict:
    """The "would you stop scrolling?" contest: 5 ideas scored by a separate editor; the winner is made."""
    cands = [c for c in (result.get("candidates") or []) if isinstance(c, dict) and c.get("topic")][:5]
    if len(cands) < 2:
        return result
    flat = str(CFG.get("video", {}).get("engine")) == "2d"
    for c in cands:
        c["models_found"] = -1 if flat else _showable(str(c.get("main_object") or c["topic"]))
    rows = "\n".join(f'{i + 1}. {c["topic"]} | world: {c.get("world", "")} | rides: {c.get("evidence", "")[:120]} | '
                     f'format: {c.get("format", "")} | '
                     f'title: {c.get("title_idea", "")} | '
                     f'idea: {c.get("angle", "")} | main thing: {c.get("main_object", "")}'
                     + ("" if flat else f' (free 3D models found: {c["models_found"] if c["models_found"] >= 0 else "unknown"})')
                     for i, c in enumerate(cands))
    visual_rule = ("visual (easy to SHOW as a simple animated drawing: one clear action you can see; invisible "
                   "things are fine when they can be drawn as arrows, bubbles or waves)" if flat else
                   "visual (easy to SHOW, the main thing has real 3D models: 0 found = hard to show)")
    prompt = f"""AUDIENCE: {(region or {}).get('audience', 'UK and US viewers, 18-44')}
{performance_txt}

CANDIDATES:
{rows}

RECENT REELS (newest first): {"; ".join(memory.recent_topics()[:6]) or "(none)"}

Score each 1-10 on: stop (would a scroller stop in the first second?), everyday (part of the viewer's own
life), surprise, talk (would people comment, tag a friend or share it — "I never knew that!"),
useful (can use, try or retell it), {visual_rule}, simple (one idea a 12-year-old gets),
title (says clearly what the viewer gets), fresh (NOT the same topic world as most recent reels: if the
last 3 reels were all kitchen or science tricks, a kitchen/science candidate scores 3 or less here).
Then pick the winner (highest total; ties → the one most like what did well before).
OUTPUT JSON ONLY: {{"scores": [{{"n": 1, "stop": 0, "everyday": 0, "surprise": 0, "talk": 0, "useful": 0,
"visual": 0, "simple": 0, "title": 0, "fresh": 0, "total": 0}}], "winner": 1, "why": "one sentence"}}"""
    try:
        from .llm import set_step as _step
        _step("topic-contest")
        out = ask_json(SCORER, prompt, max_tokens=1500)
        w = int(out.get("winner") or 1) - 1
        if not 0 <= w < len(cands):
            return result
    except Exception as e:
        log(f"Topic contest skipped ({str(e)[:150]})")
        return result
    totals = {int(s.get("n", 0)): s.get("total") for s in out.get("scores") or [] if isinstance(s, dict)}
    log("Topic contest: " + "; ".join(f'{c["topic"][:40]} {totals.get(i + 1, "?")}' for i, c in enumerate(cands))
        + f' → winner: {cands[w]["topic"][:60]} ({str(out.get("why", ""))[:150]})')
    def as_topic(c):
        t = dict(result)
        t.pop("candidates", None)                  # the writer must only see THIS topic, never the other ideas
        if c["topic"] != result.get("topic"):      # a different idea: drop the researcher's notes about its own pick
            for k in ("why_now", "audience_question", "local_hook"):
                t[k] = c.get(k) or ""
            t["audience_question"] = t["audience_question"] or c.get("title_idea", "")
            t["why_now"] = t["why_now"] or c.get("why_stop", "")
        t.update({"topic": c["topic"], "angle": c.get("angle") or result.get("angle", ""),
                  "format": c.get("format") or result.get("format", ""), "title_idea": c.get("title_idea", ""),
                  "main_object": c.get("main_object", ""), "model_search": c.get("model_search") or [],
                  "key_facts": c.get("key_facts") or (result.get("key_facts") if c["topic"] == result.get("topic")
                                                      else []),
                  "contest": {"scores": out.get("scores"), "why": out.get("why")}})
        t.pop("alternatives", None)
        return t
    win = as_topic(cands[w])
    order = sorted((i for i in range(len(cands)) if i != w), key=lambda i: -float(totals.get(i + 1) or 0))
    win["alternatives"] = [as_topic(cands[i]) for i in order[:2]]   # runners-up, if the winner can't be shown
    return win

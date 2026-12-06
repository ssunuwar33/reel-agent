"""Steps 2 + 3 — write the script with a strong hook, then have a strict reviewer improve it."""
import json

from .llm import ask_json
from .config import CFG, log

SCRIPT_SCHEMA = """{
  "title": "3-6 word on-screen title",
  "scenes": [
    {"text": "one or two spoken sentences",
     "visual_type": "stock or 3d",
     "visual": "2-4 word stock-footage search, e.g. 'lightning storm night' (always fill this, it is also the fallback)",
     "model": "only for 3d: planet | atom | dna | molecule | galaxy | blackhole",
     "colors": ["only for 3d: main colour hex", "accent colour hex"]}
  ],
  "youtube_title": "curiosity-driven title, main keyword in the first 40 characters, max 90 characters, no #Shorts",
  "youtube_description": "line 1: hook that matches the video. Then 2-3 short sentences summarising the topic with natural search keywords. Then a CTA line (subscribe / comment). No hashtags, no sources.",
  "youtube_hashtags": ["3-5 hashtags, no # sign, most relevant first (the first 3 show above the title)"],
  "youtube_tags": ["10-15 search keywords/phrases people would type into YouTube search"],
  "instagram_caption": "line 1: scroll-stopping hook under 120 characters (it shows before 'more'). Then 2-4 short lines adding value or a bonus fact. End with a question that invites comments. Line breaks allowed. No hashtags.",
  "instagram_hashtags": ["EXACTLY 3-5 hashtags, no # sign: 1-2 broad (e.g. science) + 2-3 niche/topic-specific. Instagram allows max 5."],
  "facebook_title": "short punchy title, max 60 characters",
  "facebook_description": "written for Facebook's slightly older audience: hook line, 1-2 sentences of context, then a question or 'share this with someone who...' line. No hashtags.",
  "facebook_hashtags": ["3-5 broad, popular hashtags, no # sign"]
}"""


WRITER_SYSTEM = """You are an elite short-form scriptwriter (Reels/Shorts) known for hooks that
stop the scroll and scripts with 70%+ retention. You write for the EAR: short sentences,
simple words, rhythm, curiosity loops. The narrator is a crisp, engaging female narrator."""

REVIEWER_SYSTEM = """You are a ruthless short-form video editor and fact-checker. You judge
scripts the way the Instagram/YouTube algorithm and a bored 20-year-old would. You also
make sure nothing false, misleading, unsafe or policy-breaking gets published."""


class SkipReel(Exception):
    """Raised when a reel isn't good or safe enough to post automatically."""

    def __init__(self, msg: str, topic: str = ""):
        super().__init__(msg)
        self.topic = topic


REGION_STYLE = ""


def set_region(region: dict | None) -> None:
    """Tell the writer/reviewer who this reel is for."""
    global REGION_STYLE
    if not region:
        REGION_STYLE = ""
        return
    units = "Use metric units with imperial in brackets when natural." if region["id"] == "usa" else "Use metric units."
    REGION_STYLE = f"""
AUDIENCE: {region['name']} ({', '.join(region['countries'])}). {region.get('audience', '')}
- Simple, clear, global English (many viewers speak English as a second language). No slang or idioms
  that don't travel. Short words. {units}
- Where natural, use relatable local examples (cities, foods, weather, landmarks, everyday life) of
  that region. Never stereotype or rank countries/people against each other.
- Hashtags: mix topic hashtags with 1 regional one when it helps (e.g. India, Dubai, UK, USA).
- NEVER: {'; '.join(region.get('avoid_topics', []))}."""


def _rules() -> str:
    lo, hi = CFG["script"]["target_words"]
    max3d = CFG["video"].get("max_3d_scenes", 2)
    return f"""SCRIPT RULES:
- Total spoken words: {lo}-{hi} (about 45-60 seconds).
- Scene 1 is the HOOK: max 12 words, creates instant curiosity or shock. No "Hey guys",
  no "Did you know", no greetings. Start mid-action or with a bold claim/question.
- 6-10 scenes. Each scene = 1-2 short sentences + a concrete stock-footage search.
- Open a curiosity loop early and pay it off near the end. Add a mini twist.
- Use ONLY the verified key facts provided. No invented numbers. No exaggeration.
- Last scene: a quick payoff line + soft CTA (follow / comment), max 12 words.
- VISUALS: most scenes use real stock footage ("stock"). Use "3d" for AT MOST {max3d}
  scenes, and ONLY when one of these Three.js models shows exactly what is being said:
  planet (planets, moons, Saturn, exoplanets), atom (atoms, electrons, nuclear, quantum),
  dna (genes, DNA, heredity, cells), molecule (chemistry, molecules, drugs, water, CO2),
  galaxy (galaxies, Milky Way, universe scale), blackhole (black holes, gravity, spacetime).
  Pick colours that fit the subject (e.g. Mars = #c1440e + #f4a261).
- Plain spoken English. No emojis, hashtags or stage directions inside scene text.
- Write numbers the way they are spoken naturally (e.g. "three hundred million").

POST TEXT RULES (titles, descriptions, captions, hashtags):
- Must match the video honestly. Curiosity yes, false clickbait no.
- Use words people actually search for. Hashtags must be relevant, no generic spam
  like #fyp #viral #explore.
- Instagram: max 5 hashtags. YouTube and Facebook: 3-5 hashtags.
{REGION_STYLE}"""


def write_script(topic: dict) -> dict:
    log("Writing script…")
    prompt = f"""RESEARCH:
{json.dumps(topic, indent=2, ensure_ascii=False)}

{_rules()}

Write the reel script. Return JSON in this exact shape:
{SCRIPT_SCHEMA}"""
    return ask_json(WRITER_SYSTEM, prompt)


def review_script(topic: dict, script: dict) -> dict:
    prompt = f"""RESEARCH (the only allowed facts):
{json.dumps(topic.get('key_facts', []), indent=2, ensure_ascii=False)}

{_rules()}

SCRIPT TO REVIEW:
{json.dumps(script, indent=2, ensure_ascii=False)}

Score it 1-10 on: hook strength (first 2 seconds), retention/pacing, clarity,
factual accuracy vs the research, payoff/twist, and post text quality
(title/description/caption click-worthiness, search keywords, hashtag relevance).
Then rewrite it to fix EVERY issue (keep what already works).

Return JSON:
{{
  "score": <overall 1-10 for the ORIGINAL script>,
  "issues": ["..."],
  "fact_problems": ["any claim not supported by the research"],
  "safe_to_publish": true,
  "safety_notes": "false if the topic/script touches politics, religion debates, cross-border tensions, ethnic or national stereotypes, violence, medical/financial advice, or could offend viewers in South Asia, the Gulf, Europe or the USA",
  "revised": {SCRIPT_SCHEMA}
}}"""
    return ask_json(REVIEWER_SYSTEM, prompt)


def write_and_review(topic: dict, strict: bool = False) -> tuple[dict, list]:
    """strict=True (autopilot): refuse to return a script that isn't safe and good enough."""
    script = write_script(topic)
    reviews, ok = [], False
    for round_no in range(1, CFG["script"]["max_review_rounds"] + 2):
        log(f"Reviewing script (round {round_no})…")
        review = review_script(topic, script)
        reviews.append({k: review.get(k) for k in ("score", "issues", "fact_problems", "safe_to_publish", "safety_notes")})
        log(f"Reviewer score: {review.get('score')}/10 — {len(review.get('issues', []))} issues"
            f"{'' if review.get('safe_to_publish', True) else ' — ⚠️ NOT SAFE: ' + str(review.get('safety_notes'))}")
        if review.get("safe_to_publish") is False:
            if strict:
                raise SkipReel(f"Topic judged unsafe to auto-post: {review.get('safety_notes')}", topic.get("topic", ""))
        prev_score = review.get("score", 0)
        script = review.get("revised") or script
        if prev_score >= CFG["script"]["min_review_score"] and not review.get("fact_problems"):
            ok = True
            break
        if round_no >= 2 and prev_score >= CFG["script"]["min_review_score"] - 1 and not review.get("fact_problems"):
            ok = True   # revised version of a near-pass script is good enough
            break
    if strict and not ok:
        raise SkipReel(f"Script didn't reach quality bar after {len(reviews)} reviews (last score {prev_score}).",
                       topic.get("topic", ""))
    return script, reviews


def narration(script: dict) -> str:
    return " ".join(s["text"].strip() for s in script["scenes"])

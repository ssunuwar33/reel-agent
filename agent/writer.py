"""Steps 2 + 3 — write the script with a strong hook, then have a strict reviewer improve it."""
import json

from .llm import ask_json, set_step
from .config import CFG, OUT, ROOT, log

SCRIPT_SCHEMA = """{
  "title": "3-6 word on-screen title",
  "scenes": [
    {"text": "one or two spoken sentences",
     "visual": "2-4 word stock-footage search, e.g. 'lightning storm night' (backup if 3D fails)",
     "scene3d": {"world": "one WORLD name", "particles": "optional PARTICLES name", "camera": "one CAMERA name",
                 "objects": [{"type": "OBJECT name or model", "name": "only for type model: a key from models",
                              "x": -1..1, "y": -1..1, "scale": 0.5..1.6, "anim": "ANIM name",
                              "tilt": "models only, -90..90: lean it toward the camera (60 = bird's-eye view)",
                              "turn": "models only, -180..180: spin it to show another side",
                              "color": "optional #hex", "text": "only for type label: max 3 words"}]},
     "transition": "TRANSITION name (how this scene enters)",
     "sfx": "SFX name"}
  ],
  "music_mood": "upbeat | chill | epic | mysterious",
  "models": {"short_name": {"parts": [PART, ...], "spin": 0}},
  "youtube_title": "a plain question-style title like 'How Blocks Balance Past A Table's Edge 🤔' or 'Why The Sky Is Blue 🤔': the main keyword in the first 40 characters, title case, ends with one fitting emoji, max 70 characters, no #Shorts",
  "youtube_description": "3-5 short sentences (300-600 characters) in a calm, plain tone: line 1 restates the hook as a question or surprising fact; then 2-3 sentences explaining what the video shows and the simple reason or story behind it, using natural search keywords people would type (the topic, the place, the thing); last line one fun related fact. No CTA, no hashtags, no links, no sources.",
  "youtube_hashtags": ["8-10 hashtags, no # sign, most relevant first: 3 specific to the topic, 2-3 for the subject area (e.g. science, history, psychology, food, design), 1-2 for the place or audience if relevant (e.g. qatar, india), and 1-2 broad discovery tags (e.g. facts, howitworks). Do NOT include fyp, viral, goviral or shorts (added automatically)."],
  "youtube_tags": ["10-15 search keywords/phrases people would type into YouTube search"],
  "instagram_caption": "line 1: scroll-stopping hook under 120 characters (it shows before 'more'). Then 2-4 short lines adding value or a bonus fact. End with a question that invites comments. Line breaks allowed. No hashtags.",
  "instagram_hashtags": ["EXACTLY 3-5 hashtags, no # sign: 1-2 broad (e.g. facts, history, science) + 2-3 niche/topic-specific. Instagram allows max 5."],
  "facebook_title": "the same plain question-style title, max 60 characters",
  "facebook_description": "ONE short sentence that says what the video shows. No CTA, no hashtags.",
  "facebook_hashtags": ["EXACTLY 3 relevant hashtags, no # sign. Do NOT include fyp, viral or goviral (added automatically)."]
}"""


WRITER_SYSTEM = """You are an elite short-form scriptwriter (Reels/Shorts). Your style is the calm,
matter-of-fact explainer: you drop the viewer straight into the problem, show the obvious way
failing, then walk through the real answer one simple step at a time, and stop the moment it
pays off. No hype, no selling, no outro. You write for the EAR. The narrator is a calm,
conversational female voice, like a friend showing you a trick across a table."""

REVIEWER_SYSTEM = """You are a fair, experienced short-form video editor and fact-checker. You
score honestly against the rubric you are given: a script that does what the rubric describes for
a score gets that score, even if you could still polish it. You never invent problems to look
strict, and you never let false, misleading, unsafe or policy-breaking content through."""

RUBRIC = """SCORING RUBRIC: score each criterion 1-10 using these anchors.
- hook (first line / first 1.5 seconds, weighted most): 9-10 = scene 1 opens on dramatic motion
  (something snapping, collapsing, bursting, failing) while a short line drops the viewer into the
  middle of the problem, talks to "you", and makes them need the answer. 7-8 = clearly interesting
  but the picture or the line starts a little slow. 5-6 = generic opener, "did you know", or a calm
  static first picture. 1-4 = greeting or no hook.
- retention (flow and payoff): 9-10 = each line is the next clear step, one plain "why" line,
  and it ends exactly on the payoff so it loops (no outro); a last line that flows naturally back
  into the first line when the video replays is a bonus. 7-8 = good flow, small slow spots.
  5-6 = list of facts, or ends with a CTA/outro. 1-4 = rambling. Hype words ("insane",
  "mind-blowing"), exclamation marks or "follow for more" cost at least 1 point.
- clarity (could a normal 12-year-old, or a second-language viewer, understand it after ONE watch and
  retell it in one sentence?): 9-10 = one idea, explained with an everyday comparison, every word plain,
  every sentence something you can see. 7-8 = one clear idea but one word or step needs a little
  thinking. 5-6 = two or more ideas competing (a side story such as an experiment, a study, a year or
  a myth next to the main idea counts as a second idea), OR any unexplained term (jargon, "that effect", "this
  force") OR no everyday comparison for a hidden mechanism. 1-4 = confusing.
- accuracy: 9-10 = every claim is supported by the research or is well-established textbook
  knowledge, numbers are correct. 7-8 = correct but one claim could be hedged better.
  1-6 = contains a wrong or invented claim/number (also list it in fact_errors).
- post_text (titles, descriptions, captions, hashtags): 9-10 = honest, click-worthy, searchable,
  right hashtag counts (YouTube 8-10, Facebook 3), a 3-5 sentence YouTube description with search
  keywords and no sources, and TITLES THAT SAY CLEARLY WHAT THE VIEWER GETS ("Put Salt On Ice And Watch
  This 🧊", "Why Onions Make You Cry 🧅"). 7-8 = good. 5-6 = bland, too thin, OR a vague title a stranger
  wouldn't understand ("Confusing The Wind", "Air Down To Float"). 1-4 = misleading or broken.

FACT ERRORS = only claims that are WRONG, or specific numbers/records/quotes that are neither in
the research nor well-established common knowledge. Style notes, missing nuance, or wording you
would phrase differently are NOT fact errors: put those in "suggestions"."""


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
    return f"""SCRIPT RULES:
- Total spoken words: {lo}-{hi} (about 30-40 seconds).
- EASY FOR EVERYONE (most important): a normal 12-year-old must understand it after ONE watch, with
  the sound on, and be able to retell it in one sentence.
  * ONE IDEA per reel. Cut side facts (studies, years, records, numbers) unless they ARE the idea.
    No side story: no "in 2011 scientists…", "researchers proved…", "a study found…" and no myth-busting
    detour, unless that experiment IS the topic. Explain the thing itself, not who discovered it.
  * EVERYDAY COMPARISON: explain the mechanism with something everyone has done or seen ("it's like
    balancing a broom on your hand: when it tips, you move your hand under it"). Say it right after
    the turn, then show how the real thing does the same. The comparison must be EASY TO SHOW with real
    everyday objects (a pan, a door, a balloon, a crowd, a ball) — never an abstract prop or a thin
    see-through material that can't be seen on screen (plastic wrap, a "film", a "layer", a "force field").
    Best: show the comparison with the SAME real objects the video is about.
  * NO UNEXPLAINED WORDS: no jargon (gyroscope, centre of mass, torque, friction coefficient…) unless
    you explain it in plain words in the same sentence. Never "that effect" / "this force" without
    saying what it is. Every "it" must be obvious.
  * Every sentence describes something the viewer can SEE happen in its scene.
- FLOW (follow it for every format):
  1. HOOK (scene 1, max 20 words): start in the middle of the problem and talk to "you". The
     voice starts straight away (no silent intro), and scene 1's PICTURE must already be dramatic
     motion in its first second: the thing snapping, collapsing, bursting, tipping or failing
     (say so in its "visual" and "scene3d" plan, e.g. camera "shake", anim "drop_in", sfx "impact").
     Best: the obvious way failing. E.g. "If you try stacking them so the top block hangs off
     the table, well, the whole pile just falls." / "Pull a stuck lid harder, and it only
     grips tighter." Never "Hey guys", "Did you know", a greeting, or a question to the viewer
     like "Have you ever wondered".
  2. THE TURN: one short word or line that flips to the real answer: "Instead," / "But here's
     the trick." / "So what's actually happening?"
  3. STEPS: walk through it one simple step per sentence, in order. For "how to" topics use
     plain commands ("push", "slide", "tap", "repeat"). For "how it works" and fact topics, the
     steps are what physically happens, in order ("First, the air... Then... Now...").
  4. ONE "WHY" LINE: the simple reason (science, history, psychology or design) in one plain sentence.
  5. PAYOFF: end on the result itself ("...until the top block is completely off the table.").
     Stop there: no CTA, no "follow", no question to the viewer, no summary, so the video loops.
     LOOP BONUS (only when it reads naturally, never forced): word the last line so that, when the
     video replays, it runs straight into the first line (e.g. last line "...and that's exactly why"
     → hook "pulling a stuck lid harder only makes it grip tighter"). If it would sound cut off or
     unclear, just end cleanly on the payoff.
- TONE: calm, matter-of-fact and conversational. Small spoken words are good: "well,",
  "instead,", "then", "now", "so". No hype words (insane, crazy, mind-blowing, incredible), no
  exclamation marks, no rhetorical questions after the hook.
- 6-9 scenes. Each scene = 1-2 short sentences (one step) + its 3D scene plan.
- Specific numbers, records and quotes must come from the research facts. Well-established
  textbook knowledge is fine. Never invent numbers. No exaggeration.
- VISUALS: every scene is an animated 3D scene (Three.js) that SHOWS what that line says.
  Plan "scene3d" for each scene using ONLY these names:
  WORLD: space, sky_day, sunset, night_city, ocean, desert, lab, forest, snow, storm, abstract, studio
  OBJECT (ready-made): earth, sun, moon, planet, star, rocket, satellite, airplane, car, phone,
    lightbulb, brain, heart, cell, virus, drop, mountain, tree, city, cloud, lightning, fire,
    snowflake, magnet, gear, coin, chart, arrow, clock, crystal, battery, chip, magnifier, cube,
    sphere, ring, pyramid, label
  ANIM: pop_in, fly_in_left, fly_in_right, drop_in, grow, spin, bob, float, pulse, orbit, wobble
  CAMERA: dolly_in, dolly_out, orbit, pan_left, pan_right, rise, crane_down, shake
  PARTICLES: stars, dust, rain, snow, bubbles, sparks, fireflies, none
  TRANSITION: fade, slideup, slideleft, zoomin, circleopen, smoothup, wipeleft, radial, dissolve,
    coverup, revealleft, fadewhite, squeezev, diagtl, hlwind, whip (a fast whip-pan: use for quick
    jumps in place or time, at most twice per video)
  SFX: none, pop, ding, sparkle, riser, impact
- CUSTOM MODELS (most important): the viewer must SEE the actual thing the script talks about.
  If it is not in the ready-made list (a stadium, a dam, a lock, a jet engine, a fridge, a
  bridge, a pressure cooker…), DESIGN it in "models" and use {{"type": "model", "name": "..."}}.
  Never stand in a random object (a cube or crystal) for the real thing. Design 1-4 models per
  video and reuse them across scenes (wide shot, close-up from another tilt/turn, cutaway).
  PART = {{"shape": box|cylinder|cone|sphere|hemisphere|torus|ring|plane|capsule|glow|flow,
          "pos": [x,y,z], "rot": [deg,deg,deg], "size": [...], "scale": [sx,sy,sz],
          "color": "#hex", "opacity": 0-1, "metal": 0-1, "rough": 0-1, "emissive": true,
          "arc": degrees (cut part of a cylinder/cone/sphere/torus/ring away = CUTAWAY view),
          "open": true (hollow cylinder/cone), "anim": none|spin|spin_x|bob|pulse|glow|blink,
          "array": {{"count": n, "radius": r, "arc": deg, "squash": 0.7}} (repeat in a circle/oval)
                   or {{"count": n, "step": [dx,dy,dz]}} (repeat in a row)}}
  size: box [w,h,d]; cylinder [radiusTop, radiusBottom, height]; cone [r,h]; sphere/hemisphere/
  glow [r]; torus [radius, tube]; ring [inner, outer] (flat); plane [w,h] (rot [-90,0,0] = floor);
  capsule [r, length]. Y is up. Build at any size; it is auto-scaled to fit the frame.
  FLOW = moving particles that show air, water, heat, electricity or signals travelling:
  {{"shape": "flow", "from": [x,y,z], "to": [x,y,z], "curve": bend, "color": "#hex", "count": 20,
   "speed": 0.6}}. Use flows and "glow" parts to show HOW it works, and arc cutaways to show inside.
  Use 6-40 parts, real colours, and arrays for anything repeated (seats, windows, blades, bolts).
  Example "stadium": {{"parts": [
    {{"shape":"plane","size":[6,3.6],"rot":[-90,0,0],"color":"#2f9e44"}},
    {{"shape":"cylinder","size":[5,4,1.3],"open":true,"pos":[0,0.65,0],"scale":[1,1,0.72],"color":"#8d99ae"}},
    {{"shape":"box","size":[0.28,0.14,0.14],"pos":[0,0.8,0],"color":"#c1121f","array":{{"count":70,"radius":4.45,"squash":0.72}}}},
    {{"shape":"box","size":[0.22,0.04,0.22],"pos":[0,0.22,0],"color":"#48cae4","emissive":true,"anim":"glow","array":{{"count":28,"radius":3.95,"squash":0.72}}}},
    {{"shape":"flow","from":[3.9,0.3,0],"to":[0.6,0.4,0],"curve":-0.1,"color":"#90e0ef"}},
    {{"shape":"hemisphere","size":[3.6],"scale":[1,0.45,0.72],"color":"#90e0ef","opacity":0.16}}]}}
  Show a model with tilt 30-60 for an overview, 0-15 for a side/close-up view.
- Pick worlds that FIT the topic and where it happens (a Qatar stadium = desert/sunset; a fridge
  = studio/lab). Keeping the same world for a few scenes is fine: vary the camera, tilt/turn and
  close-ups instead. 1-3 objects per scene; the hero object (usually your model) alone is best.
  x/y are screen positions (-1 left/bottom, 1 right/top). Use "arrow" to point at what the step
  is about and a "label" for a key number/word (max 3 words). Vary camera and transition every
  scene; use "shake" + "impact" only for the failure in the hook, "riser" just before the payoff.
  Pick music_mood to fit (calm explainers = chill, space/mystery = mysterious, records = epic).
- Plain spoken English. No emojis, hashtags or stage directions inside scene text.
- Write numbers the way they are spoken naturally (e.g. "three hundred million").

POST TEXT RULES (titles, descriptions, captions, hashtags):
- Must match the video honestly. Curiosity yes, false clickbait no.
- Every title (on-screen title, YouTube, Facebook) must tell a stranger what they will get or learn, in
  plain words: "Put Salt On Ice And Watch This", "Open Any Stuck Jar In 5 Seconds", "Why Onions Make You
  Cry". Never vague or poetic ("Confusing The Wind", "The Wall Around Our Sun"). Use the research's
  "title_idea" as a starting point.
- Use words people actually search for. Hashtags must be relevant, no generic spam
  like #fyp #viral #explore.
- YouTube: 8-10 hashtags and a 3-5 sentence description (no sources). Facebook: exactly 3 hashtags and a one-sentence description. Instagram: max 5 hashtags.
{REGION_STYLE}{strategy_rules()}"""


def strategy_rules() -> str:
    """Extra script rules the weekly Strategy Agent saved after looking at where real viewers drop off."""
    try:
        s = json.loads((ROOT / "strategy" / "strategy.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    rules = [str(r).strip() for r in (s.get("script_rules") or []) if str(r).strip()][:6]
    if not rules:
        return ""
    why = str(s.get("script_rules_reason") or "").strip()
    return ("\nLEARNED FROM OUR VIEWERS (follow these; they come from real retention data"
            + (f": {why}" if why else "") + "):\n" + "\n".join(f"- {r}" for r in rules))


def write_script(topic: dict) -> dict:
    log("Writing script…")
    prompt = f"""RESEARCH:
{json.dumps(topic, indent=2, ensure_ascii=False)}
(Each key fact was checked against its own source page: "verified": true = the page confirms it;
"verified": false = the page couldn't be opened, so don't use that fact's exact numbers.)

{_rules()}

Write the reel script. Return JSON in this exact shape:
{SCRIPT_SCHEMA}"""
    set_step("writing")
    return ask_json(WRITER_SYSTEM, prompt, max_tokens=16000)


WEIGHTS = {"hook": 0.30, "retention": 0.20, "clarity": 0.25, "accuracy": 0.15, "post_text": 0.10}
MIN_CLARITY_WEIGHT = 0.25


def min_clarity() -> float:
    """A script must be easy to understand to pass, whatever its other scores."""
    return float(CFG["script"].get("min_clarity", 8))


def weights() -> dict:
    """Review weights; the Strategy Agent can make the hook count even more when viewers leave early."""
    try:
        w = json.loads((ROOT / "strategy" / "strategy.json").read_text(encoding="utf-8")).get("review_weights")
        if isinstance(w, dict) and set(w) == set(WEIGHTS) and abs(sum(map(float, w.values())) - 1) < 0.02:
            w = {k: float(v) for k, v in w.items()}
            if w["clarity"] < MIN_CLARITY_WEIGHT:            # clarity never counts less than 25%
                rest = sum(v for k, v in w.items() if k != "clarity")
                k_ = (1 - MIN_CLARITY_WEIGHT) / rest
                w = {k: (MIN_CLARITY_WEIGHT if k == "clarity" else round(v * k_, 3)) for k, v in w.items()}
            return w
    except (OSError, ValueError, TypeError):
        pass
    return WEIGHTS


def _num(v, default: float = 0.0) -> float:
    """Accepts 8, 8.5, "8", "8/10"; anything else → default."""
    try:
        return float(str(v).split("/")[0].strip())
    except (TypeError, ValueError):
        return default


_KEY_ALIASES = {"hook": "hook", "retention": "retention", "pacing": "retention", "clarity": "clarity",
                "accuracy": "accuracy", "facts": "accuracy", "factualaccuracy": "accuracy",
                "posttext": "post_text", "post": "post_text", "posttextquality": "post_text", "captions": "post_text"}


def _find_scores(review: dict) -> dict:
    """Finds the 5 scores however the AI named or nested them ("Hook", "post text", "8/10", ...)."""
    pools = [review.get("scores"), review.get("score_breakdown"), review.get("criteria"), review]
    found = {}
    for pool in pools:
        if isinstance(pool, list):  # [{"criterion": "hook", "score": 8}, ...]
            pool = {str(i.get("criterion") or i.get("name")): i.get("score") for i in pool if isinstance(i, dict)}
        if not isinstance(pool, dict):
            continue
        for k, v in pool.items():
            key = _KEY_ALIASES.get("".join(ch for ch in str(k).lower() if ch.isalpha()))
            if isinstance(v, dict):
                v = v.get("score", v.get("value"))
            if key and key not in found and _num(v, -1) >= 0:
                found[key] = max(0.0, min(10.0, _num(v)))
    return found


def _save_debug(entry: dict) -> None:
    """Keeps every raw reviewer reply in out/review_debug.json so you can see exactly what it said."""
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        f = OUT / "review_debug.json"
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
        data.append(entry)
        f.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    except Exception:
        pass


def _for_review(script: dict) -> dict:
    """The reviewer judges words and post text; the 3D scene plans would only distract it."""
    out = {k: v for k, v in script.items() if k not in ("music_mood", "models")}
    out["scenes"] = [{"text": sc.get("text", "")} for sc in script.get("scenes", [])]
    return out


def review_script(topic: dict, script: dict) -> dict:
    """Judges ONE script (no rewriting here, so the reply stays short and easy to read)."""
    prompt = f"""RESEARCH FACTS (sources for specific numbers/claims):
{json.dumps(topic.get('key_facts', []), indent=2, ensure_ascii=False)}
(Checked against their source pages: "verified": false = unconfirmed. A specific number in the script that
comes only from an unconfirmed fact, or from no fact at all and isn't common knowledge, is a FACT ERROR.)

{_rules()}

{RUBRIC}

SCRIPT TO REVIEW:
{json.dumps(_for_review(script), indent=2, ensure_ascii=False)}

Score THIS script on each criterion using the rubric anchors. List real fact errors (see the
definition) and safety problems, if any. Do NOT rewrite the script.
Before scoring clarity, imagine a normal viewer who knows nothing about the topic watching it once:
write in "takeaway" the ONE simple sentence they would tell a friend afterwards (empty if they'd be
lost), and list in "unclear" every word or line they wouldn't understand.

Return JSON with exactly these keys:
{{
  "scores": {{"hook": 8, "retention": 7, "clarity": 8, "accuracy": 8, "post_text": 7}},
  "fact_errors": [],
  "takeaway": "one plain sentence a normal viewer would retell",
  "unclear": ["words or lines a normal viewer wouldn't understand"],
  "suggestions": ["max 5 short, concrete improvement notes"],
  "safe_to_publish": true,
  "safety_notes": ""
}}
(The numbers above are only an example of the format. safe_to_publish is false only if the script
touches politics, religion debates, cross-border tensions, ethnic or national stereotypes, violence,
or medical/financial advice, or could offend viewers in South Asia, the Gulf, Europe or the USA.)"""
    review, scores = {}, {}
    for attempt in (1, 2):  # ask again once if the reply can't be read
        try:
            set_step("review")
            review = ask_json(REVIEWER_SYSTEM, prompt, max_tokens=2500)
        except Exception as e:
            _save_debug({"error": str(e)[:500]})
            log(f"Reviewer reply unreadable (attempt {attempt}): {str(e)[:150]}")
            continue
        scores = _find_scores(review)
        _save_debug({"attempt": attempt, "raw": review, "scores_found": scores})
        if len(scores) >= 3:
            break
        log(f"Reviewer gave no usable scores (attempt {attempt}), asking again…")
    if not scores:
        overall = _num(review.get("score", review.get("overall_score")), -1)
        if overall < 0:
            raise RuntimeError("Reviewer gave no usable scores twice")
        scores = {k: overall for k in WEIGHTS}
    W = weights()
    for k in WEIGHTS:  # a criterion it forgot to score = average of the others
        scores.setdefault(k, round(sum(scores.values()) / len(scores), 1))
    review["scores"] = scores
    review["score"] = round(sum(scores[k] * w for k, w in W.items()), 1)
    review["fact_errors"] = [f for f in (review.get("fact_errors") or review.get("fact_problems") or [])
                             if str(f).strip() and str(f).strip().lower() not in ("none", "n/a", "no", "[]")]
    safe = review.get("safe_to_publish", True)
    review["safe_to_publish"] = not (safe is False or str(safe).strip().lower() in ("false", "no", "0"))
    return review


def improve_script(topic: dict, script: dict, review: dict) -> dict:
    """The writer rewrites its own script using the reviewer's notes (separate, focused call)."""
    notes = [f"FACT ERROR, remove or correct it: {e}" for e in review.get("fact_errors", [])]
    notes += [f"A normal viewer wouldn't understand: {u} (explain it plainly or cut it)"
              for u in (review.get("unclear") or [])[:4] if str(u).strip()]
    if review["scores"].get("clarity", 10) < min_clarity():
        notes.append("Make it simpler: ONE idea, an everyday comparison everyone knows, no unexplained words"
                     + (f" (a viewer would currently take away: {review.get('takeaway')})" if review.get("takeaway") else ""))
    notes += [str(n) for n in (review.get("suggestions") or [])[:5]]
    weakest = sorted(review["scores"].items(), key=lambda kv: kv[1])[:2]
    prompt = f"""RESEARCH:
{json.dumps(topic, indent=2, ensure_ascii=False)}
(Each key fact was checked against its own source page: "verified": true = the page confirms it;
"verified": false = the page couldn't be opened, so don't use that fact's exact numbers.)

{_rules()}

YOUR CURRENT SCRIPT:
{json.dumps(script, indent=2, ensure_ascii=False)}

EDITOR'S NOTES (score {review['score']}/10; weakest: {', '.join(f'{k} {v:g}' for k, v in weakest)}):
{chr(10).join('- ' + n for n in notes) or '- polish the hook and pacing'}

Rewrite the script fixing every note. If a fact error can't be fixed from the research, delete
that claim. Keep what already works and stay within the word limit.
Return JSON in this exact shape:
{SCRIPT_SCHEMA}"""
    try:
        set_step("rewrite")
        new = ask_json(WRITER_SYSTEM, prompt, max_tokens=16000)
        return new if new.get("scenes") else script
    except Exception as e:
        log(f"Rewrite failed ({str(e)[:120]}), keeping the current version")
        return script


def write_and_review(topic: dict, strict: bool = False) -> tuple[dict, list]:
    """Write → judge → improve, keeping the BEST version seen.

    Passes when a version reaches the pass mark with no real fact errors. If none does, the best
    safe, fact-error-free version is still used when it reaches the fallback score (so a 6.8 doesn't
    waste the slot). strict=True (autopilot) raises SkipReel otherwise, or for an unsafe topic."""
    pass_mark = float(CFG["script"].get("min_review_score", 7))
    floor = float(CFG["script"].get("fallback_min_score", pass_mark))
    rounds = int(CFG["script"].get("max_review_rounds", 2)) + 1
    script = write_script(topic)
    reviews, best = [], None
    for round_no in range(1, rounds + 1):
        log(f"Reviewing script (round {round_no}/{rounds})…")
        try:
            review = review_script(topic, script)
        except RuntimeError as e:
            log(f"Review round {round_no} failed: {e}")
            reviews.append({"round": round_no, "error": str(e)})
            continue
        sc = review["scores"]
        summary = {"round": round_no, "score": review["score"], "scores": sc,
                   "fact_errors": review["fact_errors"], "suggestions": (review.get("suggestions") or [])[:5],
                   "takeaway": review.get("takeaway", ""), "unclear": (review.get("unclear") or [])[:5],
                   "safe_to_publish": review["safe_to_publish"], "safety_notes": review.get("safety_notes")}
        reviews.append(summary)
        log(f"Score {review['score']}/10 (hook {sc['hook']:g}, retention {sc['retention']:g}, clarity {sc['clarity']:g}, "
            f"accuracy {sc['accuracy']:g}, post text {sc['post_text']:g})"
            + (f" — fact errors: {'; '.join(map(str, review['fact_errors']))[:200]}" if review["fact_errors"] else "")
            + ("" if review["safe_to_publish"] else f" — ⚠️ NOT SAFE: {review.get('safety_notes')}"))

        if not review["safe_to_publish"] and strict:
            raise SkipReel(f"Topic judged unsafe to auto-post: {review.get('safety_notes')}", topic.get("topic", ""))

        if review.get("takeaway"):
            log(f"A viewer would take away: {str(review['takeaway'])[:200]}")
        clear = sc.get("clarity", 0) >= min_clarity()
        if not clear:
            log(f"Too hard to follow (clarity {sc.get('clarity', 0):g} < {min_clarity():g})"
                + (f": {'; '.join(map(str, review.get('unclear') or []))[:200]}" if review.get("unclear") else ""))
        candidate = (not review["fact_errors"], clear, review["score"], round_no)
        if best is None or candidate > best[0]:
            best = (candidate, script, summary)
        if not review["fact_errors"] and clear and review["score"] >= pass_mark:
            break  # good enough: stop polishing
        if round_no < rounds:
            log("Improving the script with the reviewer's notes…")
            script = improve_script(topic, script, review)

    if best is None:
        if strict:
            raise SkipReel("The reviewer's replies couldn't be read (see review_debug.json)", topic.get("topic", ""))
        return script, reviews
    (clean, clear, score, round_no), best_script, best_summary = best
    passed = clean and clear and score >= pass_mark
    fallback = clean and clear and not passed and score >= floor     # never a script that's hard to understand
    verdict = "PASS" if passed else (f"OK (below {pass_mark:g} but above the fallback {floor:g})" if fallback
                                     else "below the bar")
    log(f"Best version: round {round_no}, score {score}/10 → {verdict}")
    for r in reviews:
        r["chosen"] = r.get("round") == round_no
    if strict and not (passed or fallback):
        why = ("still has fact errors" if not clean else "too hard to understand" if not clear
               else f"best score {score}/10 < {floor:g}")
        tips = "; ".join(map(str, best_summary["fact_errors"] or best_summary["suggestions"]))[:300]
        raise SkipReel(f"Script didn't pass ({why}). Main notes: {tips}", topic.get("topic", ""))
    return best_script, reviews


def narration(script: dict) -> str:
    return " ".join(s["text"].strip() for s in script["scenes"])

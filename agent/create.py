"""Main pipeline: research → script → review → voice → b-roll → render → post (see agent/autopilot.py).

Run:  python -m agent.create          (real run, needs API keys)
      python -m agent.create --demo   (free test: no API calls, sample script, silent audio)
"""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys

from . import memory
from .config import CFG, OUT, log

DEMO_TOPIC = {"topic": "How Qatar cools a stadium in the desert", "angle": "Cool only the air around people, not the building",
              "why_now": "demo", "key_facts": []}
_STADIUM = [
    {"shape": "plane", "size": [6.2, 3.6], "rot": [-90, 0, 0], "color": "#2f9e44"},
    {"shape": "ring", "size": [0.55, 0.62], "rot": [-90, 0, 0], "pos": [0, 0.02, 0], "color": "#ffffff"},
    {"shape": "box", "size": [0.05, 0.01, 3.6], "pos": [0, 0.02, 0], "color": "#ffffff"},
    {"shape": "cylinder", "size": [5.0, 4.0, 1.3], "open": True, "pos": [0, 0.65, 0], "scale": [1, 1, 0.72], "color": "#8d99ae"},
    {"shape": "cylinder", "size": [6.1, 5.1, 1.3], "open": True, "pos": [0, 1.95, 0], "scale": [1, 1, 0.72], "color": "#adb5bd"},
    {"shape": "box", "size": [0.28, 0.14, 0.14], "pos": [0, 0.8, 0], "color": "#c1121f", "array": {"count": 70, "radius": 4.45, "squash": 0.72}},
    {"shape": "box", "size": [0.28, 0.14, 0.14], "pos": [0, 2.1, 0], "color": "#9d0208", "array": {"count": 84, "radius": 5.55, "squash": 0.72}},
    {"shape": "box", "size": [0.22, 0.04, 0.22], "pos": [0, 0.22, 0], "color": "#48cae4", "emissive": True, "anim": "glow",
     "array": {"count": 28, "radius": 3.95, "squash": 0.72}},
    {"shape": "torus", "size": [5.9, 0.16], "rot": [90, 0, 0], "pos": [0, 2.75, 0], "scale": [1, 0.72, 1], "color": "#f8f9fa", "metal": 0.6},
]
_AIR = [
    {"shape": "flow", "from": [3.9, 0.3, 0], "to": [0.6, 0.4, 0], "curve": -0.1, "color": "#90e0ef", "count": 26},
    {"shape": "flow", "from": [-3.9, 0.3, 0], "to": [-0.6, 0.4, 0], "curve": -0.1, "color": "#90e0ef", "count": 26},
    {"shape": "flow", "from": [0, 0.3, 2.8], "to": [0, 0.4, 0.5], "curve": -0.1, "color": "#90e0ef", "count": 20},
    {"shape": "hemisphere", "size": [3.6], "scale": [1, 0.45, 0.72], "color": "#90e0ef", "opacity": 0.16},
]
DEMO_SCRIPT = {
    "title": "How Qatar Cools A Stadium In The Desert 🤔",
    "music_mood": "chill",
    "models": {
        "stadium": {"parts": _STADIUM},
        "stadium_cool": {"parts": _STADIUM + _AIR},
        "stadium_cut": {"parts": [dict(p, arc=250) if p["shape"] in ("cylinder", "torus") else p for p in _STADIUM] + _AIR},
        "seat_vent": {"parts": [
            {"shape": "box", "size": [3, 0.3, 2], "pos": [0, -0.15, 0], "color": "#6c757d"},
            {"shape": "box", "size": [1.2, 0.15, 1], "pos": [0, 0.9, 0], "color": "#c1121f"},
            {"shape": "box", "size": [1.2, 1.1, 0.15], "pos": [0, 1.45, -0.45], "color": "#c1121f"},
            {"shape": "cylinder", "size": [0.08, 0.08, 0.85], "pos": [0, 0.42, 0], "color": "#343a40", "metal": 0.6},
            {"shape": "box", "size": [0.9, 0.05, 0.5], "pos": [0, 0.03, 0.2], "color": "#48cae4", "emissive": True, "anim": "glow"},
            {"shape": "flow", "from": [-0.3, 0.05, 0.2], "to": [-0.2, 2.4, 0.9], "curve": 0.3, "color": "#90e0ef", "count": 18},
            {"shape": "flow", "from": [0.3, 0.05, 0.2], "to": [0.3, 2.4, 0.9], "curve": 0.3, "color": "#90e0ef", "count": 18},
            {"shape": "flow", "from": [0, 0.05, 0.3], "to": [0, 2.6, 1.0], "curve": 0.2, "color": "#caf0f8", "count": 14}]},
        "pitch_nozzle": {"parts": [
            {"shape": "plane", "size": [6, 3], "rot": [-90, 0, 0], "color": "#2f9e44"},
            {"shape": "box", "size": [0.05, 0.01, 3], "pos": [-1, 0.01, 0], "color": "#ffffff"},
            {"shape": "box", "size": [0.5, 0.6, 3.2], "pos": [-3.1, 0.3, 0], "color": "#adb5bd"},
            {"shape": "cylinder", "size": [0.16, 0.22, 0.35], "rot": [0, 0, -90], "pos": [-2.75, 0.45, 0], "color": "#343a40",
             "metal": 0.7, "array": {"count": 4, "step": [0, 0, 0.8]}},
            {"shape": "flow", "from": [-2.6, 0.45, -1.2], "to": [1.5, 0.3, -1.2], "curve": 0.2, "color": "#90e0ef", "count": 16},
            {"shape": "flow", "from": [-2.6, 0.45, -0.4], "to": [1.8, 0.3, -0.4], "curve": 0.2, "color": "#90e0ef", "count": 16},
            {"shape": "flow", "from": [-2.6, 0.45, 0.4], "to": [1.8, 0.3, 0.4], "curve": 0.2, "color": "#90e0ef", "count": 16},
            {"shape": "flow", "from": [-2.6, 0.45, 1.2], "to": [1.5, 0.3, 1.2], "curve": 0.2, "color": "#90e0ef", "count": 16},
            {"shape": "capsule", "size": [0.18, 0.7], "pos": [1, 0.55, 0.2], "color": "#ffd166"},
            {"shape": "sphere", "size": [0.17], "pos": [1, 1.15, 0.2], "color": "#e0ac69"}]},
    },
    "scenes": [
        {"text": "Cool a whole stadium in the desert, and you'd need a power station. Well, Qatar didn't.", "visual": "stadium aerial",
         "scene3d": {"world": "desert", "camera": "dolly_in", "objects": [{"type": "model", "name": "stadium", "tilt": 40, "turn": 15, "anim": "grow"}]},
         "transition": "fade", "sfx": "impact"},
        {"text": "Instead, they only cool the air around the people.", "visual": "stadium crowd",
         "scene3d": {"world": "sunset", "camera": "orbit", "objects": [{"type": "model", "name": "stadium_cool", "tilt": 60, "turn": -20}]},
         "transition": "zoomin", "sfx": "sparkle"},
        {"text": "Under every seat, there's a small grille.", "visual": "stadium seats",
         "scene3d": {"world": "studio", "camera": "dolly_in", "objects": [{"type": "model", "name": "seat_vent", "tilt": 10, "turn": -30},
                                                                         {"type": "label", "text": "UNDER YOUR SEAT"}]},
         "transition": "circleopen", "sfx": "pop"},
        {"text": "Cold air flows out slowly, right around your legs.", "visual": "air vent",
         "scene3d": {"world": "studio", "camera": "pan_right", "objects": [{"type": "model", "name": "seat_vent", "tilt": 5, "turn": 35}]},
         "transition": "slideleft", "sfx": "none"},
        {"text": "Then big nozzles by the pitch push cool air over the players.", "visual": "football pitch",
         "scene3d": {"world": "sunset", "camera": "crane_down", "objects": [{"type": "model", "name": "pitch_nozzle", "tilt": 35, "turn": 20}]},
         "transition": "smoothup", "sfx": "none"},
        {"text": "And the bowl shape traps it, like cold water sitting in a cup.", "visual": "stadium",
         "scene3d": {"world": "desert", "camera": "rise", "objects": [{"type": "model", "name": "stadium_cut", "tilt": 20, "turn": 30}]},
         "transition": "dissolve", "sfx": "riser"},
        {"text": "So the people stay cool, while the desert outside stays hot.", "visual": "desert sunset",
         "scene3d": {"world": "sunset", "camera": "dolly_out", "objects": [{"type": "model", "name": "stadium_cool", "tilt": 50, "turn": 0},
                                                                         {"type": "label", "text": "COOL INSIDE"}]},
         "transition": "fadewhite", "sfx": "none"},
    ],
    "youtube_title": "How Qatar Cools A Stadium In The Desert 🤔",
    "youtube_description": ("How do you keep a football stadium cool in the middle of the desert? Qatar's World Cup "
                            "stadiums don't cool the whole building. Small grilles under every seat and big nozzles by the "
                            "pitch blow cold air only where people are, and the bowl shape of the stadium traps it like "
                            "cold water in a cup. The idea came from how a car's air-conditioning cools just the people inside."),
    "youtube_hashtags": ["stadiumcooling", "qatar", "airconditioning", "engineering", "science", "physics",
                         "howitworks", "worldcup", "facts"],   # + fyp, goviral, viral from config
    "youtube_tags": ["stadium cooling", "qatar stadium", "how it works", "engineering explained"],
    "instagram_caption": "How a stadium stays cool in the desert.",
    "instagram_hashtags": ["science", "engineering", "qatar"],
    "facebook_title": "How Qatar Cools A Stadium In The Desert 🤔",
    "facebook_description": "How Qatar's stadiums cool only the air around people.",
    "facebook_hashtags": ["science", "engineering", "qatar"],
}
try:   # hand-written Blender scenes for the demo, so the demo needs no AI calls
    DEMO_SCRIPT["blender_plan"] = json.loads((Path(__file__).resolve().parent.parent / "blender" / "demo_stadium.json").read_text())
except Exception:
    pass


def _demo_voice(text: str, out_path) -> list[dict]:
    words, t = [], 0.3
    for w in text.split():
        d = 0.18 + 0.045 * len(w)
        words.append({"word": w, "start": t, "end": t + d})
        t += d + (0.25 if w[-1] in ".?!" else 0.06)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-t", f"{t + 0.5:.2f}", "-c:a", "libmp3lame", "-b:a", "128k", str(out_path)],
                   check=True, capture_output=True)
    return words


def make_reel(demo: bool = False, tag: str = "local", region: dict | None = None,
              strict: bool = False, exclude: list[str] | None = None, remember: bool = True) -> dict:
    """Research → script → review → voice → video. Returns the reel's metadata (files in out/)."""
    debug = OUT / "review_debug.json"
    keep = debug.read_text(encoding="utf-8") if (debug.exists() and exclude) else None  # keep notes from a 1st attempt
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    if keep:
        debug.write_text(keep, encoding="utf-8")

    from .writer import narration, SkipReel
    from .render import render as ffmpeg_render, scene_durations
    from . import hf_render
    from .broll import find_clips

    if demo:
        log("DEMO MODE — no API calls")
        topic, script, reviews = DEMO_TOPIC, DEMO_SCRIPT, []
    else:
        from .research import find_topic
        from .writer import set_region, write_and_review
        set_region(region)
        topic = find_topic(region, exclude=exclude)
        from .factcheck import verify
        from .writer import SkipReel
        options = [topic] + list(topic.pop("alternatives", None) or [])
        for n, option in enumerate(options):        # the contest winner, then its runners-up (no new research)
            try:
                option = verify(option)             # each key fact checked against its own source page
                if CFG.get("video", {}).get("engine", "blender") == "blender":
                    from .models3d import check_main
                    check_main(option, OUT / "main_check")   # a real model of the main thing
                topic = option
                break
            except SkipReel as e:
                if n + 1 >= len(options):
                    raise SkipReel(str(e), "; ".join(o.get("topic", "") for o in options)) from e
                log(f"'{option.get('topic', '')}' can't be made ({str(e)[:140]}) → runner-up "
                    f"'{options[n + 1].get('topic', '')}'")
        script, reviews = write_and_review(topic, strict=strict)

    text = narration(script)
    audio = OUT / "voice.mp3"
    from .voice import synthesize
    if demo:
        try:
            words = synthesize(text, audio, free_only=True)   # free voice, no API keys needed
        except Exception as e:
            log(f"No free voice available ({str(e)[:200]}) → silent placeholder")
            words = _demo_voice(text, audio)
    else:
        words = synthesize(text, audio)
    from .voice import restore_punctuation
    words = restore_punctuation(words, text)
    try:
        from .voice import add_turn_pauses
        words = add_turn_pauses(audio, words)
    except Exception as e:
        log(f"Turn pause skipped ({str(e)[:200]})")
    log(f"Voiceover: {words[-1]['end']:.1f}s, {len(words)} words")

    durations = scene_durations(script["scenes"], words)
    start = 0.0
    for sc, d in zip(script["scenes"], durations):        # which words are spoken during each scene (for timing)
        sc["_words"] = [(w["word"], round(w["start"], 2)) for w in words if start - 1e-6 <= w["start"] < start + d]
        start += d
    clips = [None] * len(script["scenes"]) if demo else find_clips(script["scenes"], durations)
    args = (script["scenes"], durations, clips, audio, words, script["title"], OUT)
    seed = sum(map(ord, script["title"])) % 997 + 1     # same script → same look; new script → new look

    # 1) picture track: every scene its own animated 3D world, joined with varied transitions
    visual, boundaries = None, []
    if hf_render.available() and CFG["video"].get("visual_mode", "3d") != "stock":
        try:
            from .scene3d import build_visual_track
            visual, boundaries = build_visual_track(script["scenes"], durations, clips, OUT, seed=seed,
                                                    models=script.get("models"), script=script)
        except SkipReel as e:
            raise SkipReel(str(e), topic.get("topic", "")) from None
        except Exception as e:
            log(f"3D scene builder failed, using the older edit:\n{str(e)[:1500]}")
    if not boundaries:
        t = 0.0
        for d in durations[:-1]:
            t += d
            boundaries.append(round(t, 3))
    # 2) sound: voice + a music bed that ducks under the voice + sound effects
    mix = None
    try:
        from .scene3d import mood_of
        from .sound import build_mix
        mix = build_mix(audio, round(sum(durations), 3), boundaries, script["scenes"], mood_of(script), OUT, seed=seed)
    except Exception as e:
        log(f"Sound design failed, using the plain voice:\n{str(e)[:800]}")
    # 3) captions + final encode
    if CFG["video"].get("renderer", "hyperframes") == "hyperframes" and hf_render.available():
        try:
            hf_render.render(*args, visual=visual, mix=mix)
        except Exception as e:
            log(f"HyperFrames failed, falling back to the simple FFmpeg renderer:\n{str(e)[:1500]}")
            ffmpeg_render(*args, visual=visual, mix=mix)
    else:
        if CFG["video"].get("renderer") == "hyperframes":
            log("HyperFrames not installed (run `npm ci`) — using the simple FFmpeg renderer")
        ffmpeg_render(*args, visual=visual, mix=mix)

    def clean(tags, limit):
        out = []
        for t in tags or []:
            t = t.lstrip("#").replace(" ", "")
            if t and t.lower() not in [o.lower() for o in out]:
                out.append(t)
        return out[:limit]

    ig_tags = clean(script.get("instagram_hashtags"), 5)      # Instagram hard limit = 5
    fixed = clean(CFG["posting"].get("youtube_default_hashtags") or [], 5)
    topic_tags = [t for t in clean(script.get("youtube_hashtags"), 12) if t.lower() not in {f.lower() for f in fixed}]
    yt_tags = topic_tags[:max(0, 14 - len(fixed))] + fixed      # YouTube ignores ALL hashtags if there are more than 15
    fb_topic = [t for t in clean(script.get("facebook_hashtags") or script.get("instagram_hashtags"), 5)
                if t.lower() not in {f.lower() for f in fixed}][:3]
    fb_tags = fb_topic + fixed                                  # 3 topic hashtags + #fyp #goviral #viral
    meta = {
        "release_tag": tag,
        "region": region["id"] if region else None,
        "topic": topic["topic"],
        "angle": topic.get("angle"),
        "format": topic.get("format"),
        "why_now": topic.get("why_now"),
        "title": script["title"],
        "youtube_title": script["youtube_title"],
        "youtube_description": script["youtube_description"],
        "youtube_hashtags": yt_tags,
        "youtube_tags": script.get("youtube_tags", [])[:20],
        "instagram_caption": script["instagram_caption"],
        "instagram_hashtags": ig_tags,
        "facebook_title": script.get("facebook_title") or script["title"],
        "facebook_description": script.get("facebook_description") or script["instagram_caption"],
        "facebook_hashtags": fb_tags,
        "narration": text,
        "scenes": [{k: v for k, v in s_.items() if k not in ("_words", "_beats")} for s_ in script["scenes"]],
        "sources": [f.get("source") for f in topic.get("key_facts", []) if f.get("source")],
        "reviews": reviews,
        "duration_seconds": round(words[-1]["end"] + 0.6, 1),
        "scene_durations": [round(d, 2) for d in durations],
    }
    (OUT / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    md = [f"# {script['title']}", "", f"**Topic:** {topic['topic']}", f"**Angle:** {topic.get('angle')}",
          f"**Why now:** {topic.get('why_now')}", "", "## Script"]
    md += [f"{i + 1}. {s['text']}  _(visual: {s.get('visual')})_" for i, s in enumerate(script["scenes"])]
    md += ["", "## Instagram caption", script["instagram_caption"], "", " ".join("#" + t for t in ig_tags),
           "", "## YouTube title", script["youtube_title"],
           "", "## YouTube description", script["youtube_description"], "", " ".join("#" + t for t in yt_tags),
           "", "**YouTube search tags:** " + ", ".join(meta["youtube_tags"]),
           "", "## Facebook", f"**{meta['facebook_title']}**", meta["facebook_description"],
           " ".join("#" + t for t in meta["facebook_hashtags"])]
    if meta["sources"]:
        md += ["", "## Sources"] + [f"- {s}" for s in meta["sources"]]
    if reviews:
        md += ["", "## Reviewer scores"]
        for r in reviews:
            sc = r.get("scores") or {}
            md.append(f"- Round {r.get('round')}{' ✅ chosen' if r.get('chosen') else ''}: **{r.get('score')}/10** "
                      f"(hook {sc.get('hook')}, retention {sc.get('retention')}, clarity {sc.get('clarity')}, "
                      f"accuracy {sc.get('accuracy')}, post text {sc.get('post_text')})")
            for note in (r.get("fact_errors") or []):
                md.append(f"  - ❗ fact: {note}")
            for note in (r.get("suggestions") or [])[:3]:
                md.append(f"  - {note}")
    (OUT / "script.md").write_text("\n".join(md), encoding="utf-8")

    for f in OUT.glob("seg_*.mp4"):
        f.unlink()
    for d in OUT.glob("model3d_*"):
        shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(OUT / "video-project", ignore_errors=True)  # kept as video-project.zip

    if remember and not demo:
        memory.add({"topic": topic["topic"], "title": script["title"], "release_tag": tag,
                    "slot": meta["region"], "status": "made", "posted": {}})
    log("Done ✅")
    return meta


def main() -> None:
    """python -m agent.create [--demo] [--region south_asia]  (makes a reel locally, never posts)"""
    region = None
    if "--region" in sys.argv:
        from .strategy import slot
        region = slot(sys.argv[sys.argv.index("--region") + 1])
    make_reel(demo="--demo" in sys.argv, tag=os.environ.get("RELEASE_TAG", "local"), region=region)


if __name__ == "__main__":
    main()

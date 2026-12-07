"""Main pipeline: research → script → review → voice → b-roll → render → post (see agent/autopilot.py).

Run:  python -m agent.create          (real run, needs API keys)
      python -m agent.create --demo   (free test: no API calls, sample script, silent audio)
"""
import json
import os
import shutil
import subprocess
import sys

from . import memory
from .config import OUT, log

DEMO_TOPIC = {"topic": "Why the sky is blue", "angle": "Sunlight is every colour — so why blue?",
              "why_now": "demo", "key_facts": []}
DEMO_SCRIPT = {
    "title": "Why Is The Sky Blue?",
    "music_mood": "chill",
    "scenes": [
        {"text": "The sky isn't actually blue. Not really.", "visual": "blue sky clouds",
         "scene3d": {"world": "sky_day", "camera": "dolly_in",
                     "objects": [{"type": "label", "text": "NOT BLUE?"}, {"type": "cloud", "x": 0.45, "y": 0.35, "anim": "float"}],
                     "character": {"action": "surprised"}},
         "transition": "fade", "sfx": "impact"},
        {"text": "Sunlight is a mix of every colour, all travelling together.", "visual": "sunlight rays",
         "scene3d": {"world": "space", "camera": "orbit",
                     "objects": [{"type": "sun", "x": 0.2, "y": 0.35, "scale": 1.3, "anim": "grow"},
                                 {"type": "earth", "x": -0.5, "y": -0.35, "scale": 0.7, "anim": "fly_in_left"}]},
         "transition": "zoomin", "sfx": "sparkle"},
        {"text": "When it hits our air, tiny gas molecules scatter it around.", "visual": "atmosphere earth",
         "scene3d": {"preset": "molecule", "color": "#3a7bd5"}, "transition": "circleopen", "sfx": "pop"},
        {"text": "Short blue waves scatter far more than red ones.", "visual": "light prism",
         "scene3d": {"world": "lab", "camera": "pan_right",
                     "objects": [{"type": "crystal", "x": 0.35, "y": 0.35, "color": "#4cc9f0", "anim": "spin"},
                                 {"type": "chart", "x": 0.45, "y": -0.3, "color": "#4361ee"}],
                     "character": {"action": "point"}},
         "transition": "slideleft", "sfx": "none"},
        {"text": "So blue light bounces across the whole sky and into your eyes.", "visual": "person looking up",
         "scene3d": {"world": "ocean", "camera": "rise",
                     "objects": [{"type": "sun", "x": 0.4, "y": 0.6, "scale": 0.8, "anim": "float"},
                                 {"type": "label", "text": "BLUE WINS"}],
                     "character": {"action": "explain"}},
         "transition": "smoothup", "sfx": "riser"},
        {"text": "And at sunset? Light travels through more air, so the blue is gone.", "visual": "sunset timelapse",
         "scene3d": {"world": "sunset", "camera": "crane_down",
                     "objects": [{"type": "sun", "x": 0.0, "y": 0.1, "scale": 1.2, "color": "#ff7b39", "anim": "drop_in"},
                                 {"type": "airplane", "x": 0.3, "y": 0.7, "scale": 0.7, "anim": "fly_in_right"}]},
         "transition": "fadewhite", "sfx": "impact"},
        {"text": "Follow for one more mind-blowing fact tomorrow.", "visual": "night sky stars",
         "scene3d": {"world": "night_city", "camera": "dolly_out",
                     "objects": [{"type": "phone", "x": 0.4, "y": 0.3, "anim": "wobble"}, {"type": "label", "text": "FOLLOW"}],
                     "character": {"action": "wave"}},
         "transition": "radial", "sfx": "ding"},
    ],
    "youtube_title": "Why Is The Sky Blue? (It's Not What You Think)",
    "youtube_description": "The sky isn't really blue, so why does it look that way?\nSunlight contains every colour, but our atmosphere scatters short blue wavelengths the most. That's Rayleigh scattering, and it's also why sunsets turn orange and red.\nSubscribe for a new mind-blowing science fact every day!",
    "youtube_hashtags": ["science", "physics", "sky"],
    "youtube_tags": ["why is the sky blue", "rayleigh scattering", "science facts", "physics explained"],
    "instagram_caption": "The sky isn't actually blue 🤯\n\nSunlight has every colour in it, but air scatters blue the most. Bonus: that's also why sunsets are orange.\n\nDid you know this already? 👇",
    "instagram_hashtags": ["science", "physics", "sciencefacts", "sky"],
    "facebook_title": "Why the sky is really blue",
    "facebook_description": "The sky isn't actually blue. Here's what's really going on above your head.\nShare this with someone who still thinks it's the ocean's reflection!",
    "facebook_hashtags": ["science", "didyouknow", "physics"],
}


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

    from .writer import narration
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
    log(f"Voiceover: {words[-1]['end']:.1f}s, {len(words)} words")

    durations = scene_durations(script["scenes"], words)
    clips = [None] * len(script["scenes"]) if demo else find_clips(script["scenes"], durations)
    args = (script["scenes"], durations, clips, audio, words, script["title"], OUT)
    from .config import CFG
    seed = sum(map(ord, script["title"])) % 997 + 1     # same script → same look; new script → new look

    # 1) picture track: every scene its own animated 3D world, joined with varied transitions
    visual, boundaries = None, []
    if hf_render.available() and CFG["video"].get("visual_mode", "3d") != "stock":
        try:
            from .scene3d import build_visual_track
            visual, boundaries = build_visual_track(script["scenes"], durations, clips, OUT, seed=seed)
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
    yt_tags = clean(script.get("youtube_hashtags"), 5)
    fb_tags = clean(script.get("facebook_hashtags"), 5)
    meta = {
        "release_tag": tag,
        "region": region["id"] if region else None,
        "topic": topic["topic"],
        "angle": topic.get("angle"),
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
        "facebook_hashtags": fb_tags or ig_tags,
        "narration": text,
        "scenes": script["scenes"],
        "sources": [f.get("source") for f in topic.get("key_facts", []) if f.get("source")],
        "reviews": reviews,
        "duration_seconds": round(words[-1]["end"] + 0.6, 1),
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

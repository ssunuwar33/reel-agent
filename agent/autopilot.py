"""Autopilot: make the reel for one region's slot and post it at that region's prime time.

python -m agent.autopilot --slot south_asia --slot-time 2026-12-07T14:00:00Z [--no-post] [--demo]
"""
import argparse
import os
import time
import traceback
from datetime import datetime, timezone

from . import memory, strategy
from .config import CFG, OUT, log
from .create import make_reel
from .due import slot_key
from .llm import AIError
from .writer import SkipReel

MAX_WAIT_MIN = 20  # if the reel is ready early, wait at most this long for the exact slot time


def _publish(meta: dict, tag: str) -> tuple[list[str], bool]:
    lines, ok = [], True
    for platform in CFG["posting"]["platforms"]:
        try:
            if platform == "youtube":
                from .publishers.youtube import post
            elif platform == "facebook":
                from .publishers.facebook import post
            elif platform == "instagram":
                from .publishers.instagram import post
            else:
                raise ValueError(f"Unknown platform {platform}")
            url = post(str(OUT / "reel.mp4"), meta)
            extra = {}
            if platform == "youtube":
                extra["youtube_id"] = url.rstrip("/").split("/")[-1]
            if platform == "facebook":
                extra["facebook_id"] = url.rstrip("/").split("/")[-1]
            memory.update(tag, posted={platform: url}, **extra)
            lines.append(f"✅ **{platform}**: {url}")
            log(f"{platform}: {url}")
        except KeyError as e:
            ok = False
            lines.append(f"⚠️ **{platform}**: missing GitHub secret {e}")
        except Exception as e:
            ok = False
            traceback.print_exc()
            lines.append(f"⚠️ **{platform}** failed: `{str(e)[:300]}`")
    return lines, ok


def run(slot_id: str, when: datetime, post: bool = True, demo: bool = False) -> None:
    region = strategy.slot(slot_id)
    key, tag = slot_key(slot_id, when), f"{when:%Y%m%d-%H%M}-{slot_id}"
    if os.environ.get("AUTO_SLOT") and any(h.get("slot_key") == key for h in memory.load()):
        log(f"{key} was already handled by another run, nothing to do.")
        (OUT / "log.md").write_text(f"↩️ **{slot_id}** {when:%d %b %H:%M} UTC was already handled by another run.\n")
        return
    log(f"Slot {region['name']} at {when:%Y-%m-%d %H:%M} UTC ({region.get('local_time_note', '')})")
    OUT.mkdir(exist_ok=True)

    meta, tried, reasons = None, [], []
    for attempt in range(1, 3):  # if a topic is unsafe or weak, research a different one once
        try:
            meta = make_reel(demo=demo, tag=tag, region=region, strict=True, exclude=tried, remember=False)
            break
        except SkipReel as e:
            log(f"Attempt {attempt} skipped: {e}")
            reasons.append(str(e))
            if e.topic:
                tried.append(e.topic)
        except AIError as e:  # e.g. free daily AI quota used up
            log(f"AI unavailable: {e}")
            reasons.append(f"AI unavailable: {str(e)[:200]}")
            break

    if not meta:
        memory.add({"slot": slot_id, "slot_key": key, "release_tag": tag, "status": "skipped",
                    "reason": " | ".join(reasons)})
        (OUT / "log.md").write_text(f"⏭️ **{region['name']}** slot skipped: no topic passed the quality & safety checks.\n"
                                    f"> {' | '.join(reasons)[:600]}", encoding="utf-8")
        return

    memory.add({"slot": slot_id, "slot_key": key, "release_tag": tag, "topic": meta["topic"],
                "title": meta["title"], "status": "made", "posted": {}})
    chosen = next((r for r in meta.get("reviews") or [] if r.get("chosen")), None)
    score_line = ""
    if chosen:
        sc = chosen.get("scores") or {}
        score_line = (f"Review score: **{chosen.get('score')}/10** (hook {sc.get('hook')}, retention {sc.get('retention')}, "
                      f"clarity {sc.get('clarity')}, accuracy {sc.get('accuracy')}, post text {sc.get('post_text')}) "
                      f"after {len(meta['reviews'])} round(s)\n")
    header = (f"### 🎬 {meta['title']}  ·  {region['name']}\n"
              f"Slot: {when:%d %b %H:%M} UTC ({region.get('local_time_note', '')}) · Topic: {meta['topic']}\n"
              + score_line)

    if not post:
        memory.update(tag, status="made_not_posted")
        (OUT / "log.md").write_text(header + "\n🧪 Test run: reel made, **not posted** (download it from this run's artifacts).",
                                    encoding="utf-8")
        return

    wait = (when - datetime.now(timezone.utc)).total_seconds()
    if 0 < wait <= MAX_WAIT_MIN * 60:
        log(f"Reel ready early, waiting {wait / 60:.1f} min for the slot…")
        time.sleep(wait)

    lines, ok = _publish(meta, tag)
    memory.update(tag, status="posted" if ok else "partly_posted",
                  posted_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"))
    (OUT / "log.md").write_text(header + "\n" + "\n".join(lines), encoding="utf-8")
    if not ok:
        (OUT / "had_errors").write_text("1")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", required=True)
    ap.add_argument("--slot-time", help="ISO UTC time of the slot; default: now")
    ap.add_argument("--no-post", action="store_true")
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args()
    when = (datetime.fromisoformat(a.slot_time.replace("Z", "+00:00")) if a.slot_time
            else datetime.now(timezone.utc).replace(second=0, microsecond=0))
    run(a.slot, when, post=not a.no_post, demo=a.demo)


if __name__ == "__main__":
    main()

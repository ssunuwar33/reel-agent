"""Autopilot: make the reel for one region's slot and post it at that region's prime time.

python -m agent.autopilot --slot south_asia --slot-time 2026-12-07T14:00:00Z [--no-post] [--demo]
"""
import argparse
import json
import re
import os
import time
import traceback
from datetime import datetime, timedelta, timezone

from . import memory, strategy
from .config import CFG, OUT, log
from .create import make_reel
from .due import slot_key
from .llm import AIError
from .writer import SkipReel

MAX_WAIT_MIN = 260  # if the reel is ready early, wait (up to this long) and post at the exact slot time
MAKE_MIN = 215            # about how long one reel takes to make (research → render → checks)
LIMIT_WAIT_MAX_MIN = 100  # if the Claude plan's usage limit resets soon enough, wait for it instead of skipping


def _limit_reset(msg: str):
    """'You've hit your 5-hour limit · resets 5pm (UTC)' → that time today/tomorrow (UTC), else None."""
    if not re.search(r"limit", msg, re.I):
        return None
    m = re.search(r"resets\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", msg, re.I)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    now = datetime.now(timezone.utc)
    t = now.replace(hour=h % 24, minute=mi, second=0, microsecond=0)
    if t < now - timedelta(minutes=5):
        t += timedelta(days=1)
    return t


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
                meta["_facebook_video_id"] = extra["facebook_id"]     # Instagram's backup source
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


def _credit(meta: dict) -> None:
    """NASA asks to be acknowledged when its models or maps are used: one short line in each description."""
    try:
        models = json.loads((OUT / "models.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if any(m.get("source") == "nasa" for m in models.values()):
        line = "3D: NASA"
        for k in ("youtube_description", "facebook_description", "instagram_caption"):
            if meta.get(k) and line not in meta[k]:
                meta[k] = meta[k].rstrip() + f"\n\n{line}"


def _usage_block(tag: str | None = None, skipped_entry: dict | None = None) -> str:
    """Saves this reel's Claude/Gemini token use and returns a short markdown summary for the log."""
    from . import llm
    u = llm.usage_summary()
    t = u["total"]
    tokens = {"in": t["all_in"], "out": t["output"], "cache_read": t["cache_read"], "calls": t["calls"],
              "searches": t["searches"], "api_usd": t["api_usd"],
              "steps": {k: {"in": v["all_in"], "out": v["output"], "calls": v["calls"]} for k, v in u["steps"].items()}}
    (OUT / "ai_usage.json").write_text(json.dumps(u, indent=2), encoding="utf-8")
    if skipped_entry is not None:
        skipped_entry["ai_tokens"] = tokens
    elif tag:
        memory.update(tag, ai_tokens=tokens)
    if not t["calls"]:
        return ""
    today = datetime.now(timezone.utc).date().isoformat()
    hist = memory.load() + ([skipped_entry] if skipped_entry else [])
    day = [h for h in hist if h.get("date") == today and h.get("ai_tokens")]
    day_in = sum(h["ai_tokens"]["in"] for h in day)
    day_out = sum(h["ai_tokens"]["out"] for h in day)
    rows = "\n".join(f"| {k} | {v['calls']} | {v['all_in']:,} | {v['output']:,} |" for k, v in u["steps"].items())
    usd = (f" · would be ≈ ${t['api_usd']:.2f} on the paid API (on your Claude plan it costs nothing extra)"
           if t["api_usd"] else "")
    return (f"\n\n🧮 **AI usage for this reel:** {t['all_in']:,} tokens in ({t['cache_read']:,} from cache) · "
            f"{t['output']:,} out · {t['calls']} calls{usd}\n\n| step | calls | tokens in | tokens out |\n|---|---|---|---|\n"
            f"{rows}\n\n**Today so far:** {len(day)} reel(s) · {day_in:,} tokens in · {day_out:,} out\n")


def run(slot_id: str, when: datetime, post: bool = True, demo: bool = False) -> None:
    region = strategy.slot(slot_id)
    key, tag = slot_key(slot_id, when), f"{when:%Y%m%d-%H%M}-{slot_id}"
    OUT.mkdir(exist_ok=True)
    if os.environ.get("AUTO_SLOT") and any(h.get("slot_key") == key for h in memory.load()):
        log(f"{key} was already handled by another run, nothing to do.")
        (OUT / "log.md").write_text(f"↩️ **{slot_id}** {when:%d %b %H:%M} UTC was already handled by another run.\n")
        return
    log(f"Slot {region['name']} at {when:%Y-%m-%d %H:%M} UTC ({region.get('local_time_note', '')})")
    OUT.mkdir(exist_ok=True)
    from . import llm
    llm.reset_usage()

    QC = CFG.get("quality_check", {}) or {}
    remakes, remake_min = int(QC.get("remakes", 2)), int(QC.get("remake_min", 50))
    base_tag, tried, failed = tag, [], []
    for round_no in range(remakes + 1):
        tag = base_tag if round_no == 0 else f"{base_tag}-r{round_no}"
        meta, reasons = None, []
        attempt, waited = 0, False
        while attempt < 4:  # if a topic is unsafe, weak, unshowable or too hard to explain simply, try up to 3 others
            attempt += 1
            try:
                meta = make_reel(demo=demo, tag=tag, region=region, strict=True, exclude=tried, remember=False)
                break
            except SkipReel as e:
                log(f"Attempt {attempt} skipped: {e}")
                reasons.append(str(e))
                if e.topic:
                    tried.append(e.topic)
            except AIError as e:  # e.g. the Claude plan's 5-hour limit, or the free AI quota used up
                reset = _limit_reset(str(e))
                wait = (reset - datetime.now(timezone.utc)).total_seconds() + 120 if reset else None
                # a reel takes ~3.5 h: wait only if it can still go out at most ~30 min after the slot time
                if (not waited and wait and 0 < wait <= LIMIT_WAIT_MAX_MIN * 60
                        and reset + timedelta(minutes=MAKE_MIN) <= when + timedelta(minutes=30)):
                    log(f"Claude usage limit reached; it resets at {reset:%H:%M} UTC → waiting {wait / 60:.0f} min, then trying again")
                    time.sleep(wait)
                    waited, attempt = True, attempt - 1
                    continue
                log(f"AI unavailable: {e}")
                reasons.append(f"AI unavailable: {str(e)[:200]}")
                break

        if not meta:
            entry = {"slot": slot_id, "slot_key": key, "release_tag": tag, "status": "skipped",
                     "reason": " | ".join(reasons), "date": datetime.now(timezone.utc).date().isoformat()}
            usage = _usage_block(skipped_entry=entry)
            memory.add(entry)
            (OUT / "log.md").write_text(f"⏭️ **{region['name']}** slot skipped: no topic passed the quality & safety checks.\n"
                                        f"> {' | '.join(reasons)[:600]}" + usage, encoding="utf-8")
            return

        memory.add({"slot": slot_id, "slot_key": key, "release_tag": tag, "topic": meta["topic"],
                    "title": meta["title"], "format": meta.get("format"), "status": "made", "posted": {}})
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

        qa_res, blocking = {}, bool(CFG.get("quality_check", {}).get("block", False))
        if CFG.get("quality_check", {}).get("enabled", True) and not demo:
            try:
                from . import qa
                qa_res = qa.check(meta)
                memory.update(tag, quality_check={k: qa_res.get(k) for k in ("verdict", "score", "problems")})
                header += qa.report(qa_res, blocking)
            except Exception as e:
                log(f"Final check skipped ({str(e)[:200]})")

        if not meta:
            return
        # the final check failed it: make a NEW reel (a different topic) if there is still time before the slot
        left = (when + timedelta(minutes=15) - datetime.now(timezone.utc)).total_seconds() / 60
        if (post and not demo and blocking and qa_res.get("verdict") == "fail" and round_no < remakes
                and left >= remake_min):
            failed.append(f"{meta['topic']} ({qa_res.get('score')}/10)")
            tried.append(meta["topic"])
            memory.update(tag, status="held_by_check")
            log(f"Final check failed '{meta['topic']}' ({qa_res.get('score')}/10) → {left:.0f} min left before the "
                f"slot, making a new reel with another topic (remake {round_no + 1}/{remakes})")
            continue
        break
    if failed:
        header += "\n♻️ Remade after the final check failed: " + "; ".join(failed) + "\n"
    _credit(meta)
    usage = _usage_block(tag)
    if not post:
        memory.update(tag, status="made_not_posted")
        (OUT / "log.md").write_text(header + "\n🧪 Test run: reel made, **not posted** (download it from this run's artifacts)."
                                    + usage, encoding="utf-8")
        return
    if blocking and qa_res.get("verdict") == "fail":
        memory.update(tag, status="held_by_check")
        (OUT / "log.md").write_text(header + "\n⛔ Not posted: the final check failed it (the reel is in this run's "
                                    "artifacts)." + usage, encoding="utf-8")
        return

    wait = (when - datetime.now(timezone.utc)).total_seconds()
    if 0 < wait <= MAX_WAIT_MIN * 60:
        log(f"Reel ready early, waiting {wait / 60:.1f} min for the slot…")
        time.sleep(wait)

    lines, ok = _publish(meta, tag)
    memory.update(tag, status="posted" if ok else "partly_posted",
                  posted_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"))
    (OUT / "log.md").write_text(header + "\n" + "\n".join(lines) + usage, encoding="utf-8")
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

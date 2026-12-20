"""Tiny, dependency-free check run every hour: is a region's reel due in the next ~75 minutes?

Prints GitHub Actions outputs:  due=true|false, slot=<id>, slot_time=<ISO UTC>
Usage:  python3 agent/due.py [--now 2026-12-07T13:40:00Z]
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EARLY = timedelta(minutes=245)  # start making the reel up to ~4 h before its slot (a sharp Blender reel takes ~3.5 h)…
LATE = timedelta(minutes=150)   # …or up to 2.5 h after it: GitHub often starts or skips scheduled runs late


SCHEDULE_FILE = ROOT / "strategy" / "schedule.json"


def owner_schedule() -> dict:
    """The owner's own schedule settings (strategy/schedule.json), which the Strategy Agent never changes:
    {"reels_per_day": 2, "off": ["gulf"]}."""
    try:
        return json.loads(SCHEDULE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def with_owner(strategy: dict) -> dict:
    """The strategy with the owner's per-region settings (name, countries, days, themes…) laid on top."""
    over = owner_schedule().get("slots") or {}
    if not over:
        return strategy
    s = dict(strategy)
    s["slots"] = [{**sl, **over.get(sl["id"], {})} for sl in strategy["slots"]]
    return s


def active_slots(strategy: dict, day) -> list[dict]:
    """Slots that run on a given UTC date (even/odd alternate when reels_per_day < 4). The owner's schedule
    file can switch regions off and caps the number of reels per day (highest priority kept)."""
    own = owner_schedule()
    strategy = with_owner(strategy)
    off = set(own.get("off") or [])
    cap = own.get("reels_per_day")
    every_day = (cap or strategy.get("reels_per_day", 3)) >= 4
    out = []
    for s in strategy["slots"]:
        if s["id"] in off:
            continue
        rule = s.get("days", "daily")
        if (every_day or rule == "daily" or (rule == "even" and day.toordinal() % 2 == 0)
                or (rule == "odd" and day.toordinal() % 2 == 1)):
            out.append(s)
    if cap and len(out) > int(cap):
        out = sorted(out, key=lambda s: s.get("priority", 9))[: int(cap)]
    return out


def slot_key(slot_id: str, when: datetime) -> str:
    return f"{slot_id}@{when.strftime('%Y-%m-%dT%H:%MZ')}"


def find_due(now: datetime) -> tuple[dict, datetime] | None:
    strategy = json.loads((ROOT / "strategy" / "strategy.json").read_text(encoding="utf-8"))
    hist_file = ROOT / "memory" / "history.json"
    history = json.loads(hist_file.read_text() or "[]") if hist_file.exists() else []
    done = {h.get("slot_key") for h in history}
    made = []   # (region, time) of every reel already made, including ones started by hand
    for h in history:
        try:
            sid, t = h["slot_key"].split("@")
            made.append((sid, datetime.strptime(t, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)))
        except (KeyError, ValueError):
            pass
    candidates = []
    for offset in (-1, 0, 1):
        day = (now + timedelta(days=offset)).date()
        for s in active_slots(strategy, day):
            hh, mm = map(int, s["time_utc"].split(":"))
            when = datetime(day.year, day.month, day.day, hh, mm, tzinfo=timezone.utc)
            near = any(sid == s["id"] and abs(t - when) <= timedelta(hours=3) for sid, t in made)
            if -LATE <= when - now <= EARLY and slot_key(s["id"], when) not in done and not near:
                candidates.append((when, s.get("priority", 9), s))
    if not candidates:
        return None
    when, _, slot = sorted(candidates, key=lambda c: (c[0], c[1]))[0]
    return slot, when


def main() -> None:
    now = datetime.now(timezone.utc)
    if "--now" in sys.argv:
        now = datetime.fromisoformat(sys.argv[sys.argv.index("--now") + 1].replace("Z", "+00:00"))
    paused = os.environ.get("AUTOPILOT", "on").strip().lower() in ("off", "false", "pause", "paused", "0")
    res = None if paused else find_due(now)
    lines = ["due=false"] if not res else [
        "due=true", f"slot={res[0]['id']}", f"slot_time={res[1].strftime('%Y-%m-%dT%H:%M:%SZ')}"]
    print(("Autopilot is paused. " if paused else "") + " ".join(lines))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()

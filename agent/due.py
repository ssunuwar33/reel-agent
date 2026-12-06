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
EARLY = timedelta(minutes=75)   # make the reel up to 75 min before its slot…
LATE = timedelta(minutes=45)    # …or up to 45 min after it, if GitHub started us late


def active_slots(strategy: dict, day) -> list[dict]:
    """Slots that run on a given UTC date (even/odd alternate when reels_per_day < 4)."""
    every_day = strategy.get("reels_per_day", 3) >= 4
    out = []
    for s in strategy["slots"]:
        rule = s.get("days", "daily")
        if (every_day or rule == "daily" or (rule == "even" and day.toordinal() % 2 == 0)
                or (rule == "odd" and day.toordinal() % 2 == 1)):
            out.append(s)
    return out


def slot_key(slot_id: str, when: datetime) -> str:
    return f"{slot_id}@{when.strftime('%Y-%m-%dT%H:%MZ')}"


def find_due(now: datetime) -> tuple[dict, datetime] | None:
    strategy = json.loads((ROOT / "strategy" / "strategy.json").read_text(encoding="utf-8"))
    hist_file = ROOT / "memory" / "history.json"
    done = {h.get("slot_key") for h in json.loads(hist_file.read_text() or "[]")} if hist_file.exists() else set()
    candidates = []
    for offset in (-1, 0, 1):
        day = (now + timedelta(days=offset)).date()
        for s in active_slots(strategy, day):
            hh, mm = map(int, s["time_utc"].split(":"))
            when = datetime(day.year, day.month, day.day, hh, mm, tzinfo=timezone.utc)
            if -LATE <= when - now <= EARLY and slot_key(s["id"], when) not in done:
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

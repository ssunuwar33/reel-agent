"""The Strategy Agent: decides which region gets which kind of topic, and when to post.

  python -m agent.strategy weekly     # review the data, update strategy.json, write a report
  python -m agent.strategy show       # print today's posting plan
"""
import json
import sys
from datetime import date, datetime, timedelta, timezone

from . import memory
from .config import ROOT, log
from .due import active_slots

FILE = ROOT / "strategy" / "strategy.json"
REPORTS = ROOT / "strategy" / "reports"


def local_note(sl: dict, day: date | None = None) -> str:
    """'7:30 pm India, 7 pm Pakistan…' for the slot's UTC time (handles summer time)."""
    from zoneinfo import ZoneInfo
    day = day or datetime.now(timezone.utc).date()
    hh, mm = map(int, sl["time_utc"].split(":"))
    utc = datetime(day.year, day.month, day.day, hh, mm, tzinfo=timezone.utc)
    parts = []
    for label, tzname in sl.get("timezones", []):
        t = utc.astimezone(ZoneInfo(tzname))
        parts.append(f"{t.strftime('%I:%M %p').lstrip('0').replace(':00', '').lower()} {label}")
    return ", ".join(parts)


def load() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8"))


def save(s: dict) -> None:
    FILE.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")


def slot(slot_id: str) -> dict:
    s = load()
    for sl in s["slots"]:
        if sl["id"] == slot_id:
            return {**sl, "local_time_note": local_note(sl), "avoid_topics": s.get("avoid_topics", []),
                    "upcoming_events": [e for e in s.get("upcoming_events", [])
                                        if slot_id in (e.get("regions") or [slot_id])],
                    "learnings": s.get("learnings", [])}
    raise KeyError(f"Unknown region slot '{slot_id}'. Known: {[x['id'] for x in s['slots']]}")


def plan(day: date | None = None) -> list[str]:
    s, day = load(), day or datetime.now(timezone.utc).date()
    return [f"{sl['time_utc']} UTC  {sl['name']:<14} ({local_note(sl, day)})"
            for sl in sorted(active_slots(s, day), key=lambda x: x["time_utc"])]


SYSTEM = """You are the head of content strategy for a fast-growing English-language science &
"how it works" Shorts/Reels channel on YouTube and Facebook. Main audience: South Asia (India,
Nepal, Bhutan, Bangladesh, Pakistan) and the Gulf (UAE, Saudi Arabia, Qatar, Kuwait, Oman,
Bahrain); secondary: Europe and the USA. You make decisions from data when there is enough of it,
and from well-known platform and regional viewing habits when there isn't, and you say which is which.
You protect the channel: no politics, religion debates or cross-border tensions."""


def _usage_last_week(today) -> str:
    """AI token use over the last 7 days, from the agent's memory (no AI call needed)."""
    from datetime import timedelta
    from . import memory
    since = (today - timedelta(days=7)).isoformat()
    recs = [h for h in memory.load() if h.get("date", "") >= since and h.get("ai_tokens")]
    if not recs:
        return ""
    tin = sum(h["ai_tokens"]["in"] for h in recs)
    tout = sum(h["ai_tokens"]["out"] for h in recs)
    steps: dict = {}
    for h in recs:
        for k, v in (h["ai_tokens"].get("steps") or {}).items():
            st = steps.setdefault(k, [0, 0])
            st[0] += v["in"]
            st[1] += v["out"]
    rows = "\n".join(f"| {k} | {a:,} | {b:,} |" for k, (a, b) in sorted(steps.items(), key=lambda x: -x[1][0] - x[1][1]))
    return (f"\n## AI usage, last 7 days\n{len(recs)} reels · {tin:,} tokens in · {tout:,} out "
            f"(≈ {(tin + tout) // max(1, len(recs)):,} per reel)\n\n| step | tokens in | tokens out |\n|---|---|---|\n{rows}\n")


def weekly() -> None:
    from .analytics import collect
    from .llm import ask_json, set_step

    s = load()
    hist = [h for h in memory.load() if h.get("slot")][-60:]
    data = collect()
    today = date.today()
    prompt = f"""Today is {today:%A %d %B %Y}. Review last weeks and plan the next 7 days.

CURRENT STRATEGY:
{json.dumps(s, indent=2, ensure_ascii=False)}

WHAT THE AGENT POSTED (most recent last):
{json.dumps([{k: h.get(k) for k in ('date', 'slot', 'topic', 'status', 'posted_utc', 'posted')} for h in hist], indent=1, ensure_ascii=False)}

ANALYTICS (YouTube + Facebook; may be partial while the channel is new):
{json.dumps(data, indent=1, ensure_ascii=False, default=str)[:60000]}

TASKS:
1. Use web search to find notable events, festivals, holidays, launches, matches, exams and
   seasonal moments in each region for the next 7-10 days (e.g. Diwali, Eid, Ramadan,
   cricket series, ISRO/NASA launches, school exams, heatwaves). Skip political/religious-debate angles;
   festivals are fine as neutral, friendly science hooks (e.g. "the chemistry of fireworks").
2. Judge which regions, posting times and themes performed best. Compare reels of similar age.
   Be careful with tiny samples (fewer than ~5 reels per region = early signal only).
3. Adjust: posting time per region (HH:MM UTC, hour must be in {s['allowed_hours_utc']}),
   themes per region, priority, and reels_per_day (3 or 4). Keep changes gradual (max ±2h per week).
4. Write a short, plain-English weekly report for the channel owner.

Return JSON:
{{
  "reels_per_day": 3,
  "slots": [{{"id": "south_asia", "time_utc": "14:00", "days": "daily|even|odd", "priority": 1,
             "themes": ["..."], "audience": "updated audience description"}}],
  "upcoming_events": [{{"date": "YYYY-MM-DD", "event": "...", "regions": ["south_asia"], "angle": "science hook idea"}}],
  "learnings": ["max 8 short bullet learnings that should guide topic choice"],
  "report_markdown": "## This week in numbers ... ## What worked ... ## Changes for next week ... ## Upcoming moments ..."
}}"""
    log("Strategy Agent: reviewing the week…")
    set_step("strategy")
    new = ask_json(SYSTEM, prompt, web_search=True, max_tokens=16000)

    allowed = set(s["allowed_hours_utc"])
    by_id = {x["id"]: x for x in s["slots"]}
    for upd in new.get("slots", []):
        cur = by_id.get(upd.get("id"))
        if not cur:
            continue
        t = str(upd.get("time_utc", cur["time_utc"]))
        try:
            hh, mm = map(int, t.split(":"))
            if hh in allowed and 0 <= mm < 60:
                cur["time_utc"] = f"{hh:02d}:{mm:02d}"
        except ValueError:
            pass
        for k in ("days", "priority", "themes", "audience"):
            if upd.get(k):
                cur[k] = upd[k]
    if new.get("reels_per_day") in (3, 4):
        s["reels_per_day"] = new["reels_per_day"]
    s["upcoming_events"] = [e for e in new.get("upcoming_events", [])
                            if e.get("date", "") >= today.isoformat()][:30]
    s["learnings"] = new.get("learnings", s.get("learnings", []))[:8]
    s["updated"], s["updated_by"] = today.isoformat(), "weekly strategy review"
    save(s)

    REPORTS.mkdir(parents=True, exist_ok=True)
    report = (f"# 📊 Weekly strategy report: {today:%d %b %Y}\n\n{new.get('report_markdown', '')}\n\n"
              f"## Posting plan for next week (UTC)\n" +
              "\n".join(f"- **{x['name']}**: {x['time_utc']} UTC = {local_note(x)} ({x.get('days')}), "
                        f"themes: {', '.join(x.get('themes', [])[:4])}"
                        for x in sorted(s["slots"], key=lambda x: x.get("priority", 9))) +
              f"\n\nReels per day: **{s['reels_per_day']}**\n")
    report += _usage_last_week(today)
    (REPORTS / f"{today.isoformat()}.md").write_text(report, encoding="utf-8")
    (ROOT / "out").mkdir(exist_ok=True)
    (ROOT / "out" / "report.md").write_text(report, encoding="utf-8")
    log("Strategy updated ✅")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    if cmd == "weekly":
        weekly()
    else:
        for d in (0, 1):
            day = datetime.now(timezone.utc).date() + timedelta(days=d)
            print(f"\n{day:%a %d %b}:")
            print("\n".join("  " + p for p in plan(day)))

"""Final quality check: Claude watches the finished reel before it's posted.

It combines two things:
1. Hard facts from the run log: scenes that timed out, fell back to a still or a backup world, rendered in
   fast mode, main things with no real model.
2. A look at stills from the finished video against the narration: does every moment show what's being
   said, do real things look real (not built from boxes/cylinders), are there broken/empty frames, hidden
   text, and would a normal viewer understand it?

Watch-only by default (quality_check.block: false): the verdict is written into the run report and the
history, but nothing is held back. With block: true a failing reel isn't posted.
"""
import json
import re
import subprocess
from pathlib import Path

from .config import CFG, OUT, log
from .llm import ask_json

try:
    from .llm import set_step
except ImportError:
    def set_step(_name):
        pass

Q = CFG.get("quality_check", {})

QA_SYSTEM = """You are the final quality checker of a short explainer reel (vertical video, female voiceover,
3D or 2.5D animated scenes). You are strict but fair, and you judge it the way a normal viewer on their phone would see it."""


def _facts(run_log: str) -> dict:
    f = {
        "fast_mode_scenes": len(re.findall(r"→ fast mode", run_log)),
        "timed_out": len(re.findall(r"Blender scene failed \(timed out", run_log)),
        "still_backups": len(re.findall(r"→ a still of the same scene", run_log)),
        "other_backups": len(re.findall(r"→ backup visual|→ Three\.js", run_log)),
        "missing_models": [],
    }
    m = re.findall(r"No ready model for: ([^\n→]+)", run_log)
    if m:
        f["missing_models"] = [x.strip() for x in m[-1].split(",") if x.strip()]
    sc = re.findall(r"^Scenes: (.+)$", run_log, re.M)
    if sc:
        kinds = re.findall(r"\d+:(\w+)/", sc[-1])
        f["scenes"] = len(kinds)
        f["non_3d_scenes"] = sum(1 for k in kinds if k not in ("blender", "2d"))
    return f


def _sheet(video: Path, duration: float, n: int, dest: Path) -> list[float]:
    """n stills spread over the reel, numbered with their time, on one contact sheet."""
    from PIL import Image, ImageDraw, ImageFont
    times = [round(duration * (k + 0.5) / n, 2) for k in range(n)]
    tiles = []
    for k, t in enumerate(times):
        png = dest.parent / f"qa_{k:02d}.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "scale=270:480", str(png)], check=True)
        tiles.append(Image.open(png).convert("RGB"))
        png.unlink(missing_ok=True)
    cols = 6
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 274, rows * 506), (255, 255, 255))
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
    except OSError:
        font = ImageFont.load_default()
    d = ImageDraw.Draw(sheet)
    for k, (im, t) in enumerate(zip(tiles, times)):
        x, y = (k % cols) * 274, (k // cols) * 506
        sheet.paste(im, (x + 2, y + 2))
        d.text((x + 6, y + 482), f"#{k + 1}  {t:.1f}s", font=font, fill=(0, 0, 0))
    sheet.save(dest, "JPEG", quality=85)
    return times


def check(meta: dict) -> dict:
    """→ {"verdict": "pass"|"fail", "problems": [...], "facts": {...}, "score": 0-10, "summary": str}"""
    video = OUT / "reel.mp4"
    run_log = (OUT / "run.log").read_text(encoding="utf-8") if (OUT / "run.log").exists() else ""
    facts = _facts(run_log)
    problems = []
    backups = max(facts["still_backups"] + facts["other_backups"], facts.get("non_3d_scenes", 0))
    if backups > int(Q.get("max_backup_scenes", 1)):
        problems.append(f"{backups} scene(s) couldn't be rendered in 3D and fell back to a still or backup")
    res = {"verdict": "pass", "problems": problems, "facts": facts, "score": None, "summary": ""}
    if not video.exists():
        res.update(verdict="fail", problems=problems + ["no finished video"])
        return res

    # what is said when: each scene's text with its time range
    lines, t = [], 0.0
    for sc, d in zip(meta.get("scenes") or [], meta.get("scene_durations") or []):
        lines.append(f"{t:.1f}-{t + d:.1f}s: {sc.get('text', '')}")
        t += d
    times = _sheet(video, float(meta.get("duration_seconds") or 30), int(Q.get("frames", 12)), OUT / "qa_sheet.jpg")
    prompt = f"""REEL: "{meta.get('title', '')}"
NARRATION (time → what the voice says):
{chr(10).join(lines) or meta.get('narration', '')}

The image qa_sheet.jpg shows {len(times)} stills from the finished reel, numbered with their time.
Check, still by still, against what is being said at that time:
1. MATCH: does the picture show what the voice says at that moment (the right object doing the right thing)?
2. REAL: {"in this 2.5D style (shaded drawings mixed with real-looking pictures of objects and people), is every real thing RECOGNISABLE (right silhouette and details), at a believable size, standing on something (not floating, not a person on a table), and does it all look like ONE scene? Real-looking pictures next to drawn effects (arrows, labels, bubbles, glow) are the intended style and are fine" if str(CFG.get("video", {}).get("engine")) == "2d" else "do real things (people, hands, animals, vehicles, machines, food, planets, tools) look like real models — not boxes, cones, cylinders or plain balls pretending to be them?"}
3. BROKEN: empty, black, white-flash, blurry-mush or nearly empty frames; a scene from a different world
   (snow, a studio) that doesn't fit the story; text hidden behind other text.
4. UNDERSTANDABLE: would a normal 12-year-old understand the idea from this video?
A reel FAILS if 3 or more stills don't match or look broken/fake, or if it wouldn't be understood.
OUTPUT JSON ONLY: {{"pass": true, "score": 1-10, "problems": ["#5 (12.4s): …"], "summary": "one sentence"}}"""
    try:
        set_step("qa")
        out = ask_json(QA_SYSTEM, prompt, max_tokens=2500, images=[str(OUT / "qa_sheet.jpg")])
        res["score"] = out.get("score")
        res["summary"] = str(out.get("summary", ""))[:300]
        res["problems"] = problems + [str(p)[:200] for p in (out.get("problems") or [])][:8]
        if out.get("pass") is False:
            res["verdict"] = "fail"
    except Exception as e:
        log(f"Final check couldn't look at the video ({str(e)[:150]})")
    if problems:
        res["verdict"] = "fail"
    (OUT / "quality_check.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"Final check: {res['verdict'].upper()}" + (f" ({res['score']}/10)" if res.get("score") else "")
        + (f" — {'; '.join(res['problems'][:3])[:300]}" if res["problems"] else ""))
    return res


def report(res: dict, blocking: bool) -> str:
    """Markdown block for the run report."""
    if not res:
        return ""
    head = "✅ **Final check: pass**" if res["verdict"] == "pass" else (
        "⛔ **Final check: FAIL — not posted**" if blocking else "⚠️ **Final check: would fail** (watch-only, posted anyway)")
    score = f" · {res['score']}/10" if res.get("score") else ""
    body = "".join(f"\n- {p}" for p in res.get("problems") or [])
    return f"\n\n{head}{score}" + (f"\n> {res['summary']}" if res.get("summary") else "") + body + "\n"

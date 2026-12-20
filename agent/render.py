"""Step 4c — build the vertical reel with FFmpeg: clips + voice + word-by-word captions."""
import random
from pathlib import Path
import shutil
import subprocess

from .config import CFG, MUSIC_DIR, log
from .voice import ends_with

V = CFG["video"]
W, H, FPS = V["width"], V["height"], V["fps"]

GRADIENTS = [("0x0f2027", "0x2c5364"), ("0x141e30", "0x243b55"), ("0x1a2a6c", "0xb21f1f"),
             ("0x0b486b", "0xf56217"), ("0x3a1c71", "0xd76d77"), ("0x000428", "0x004e92")]


def _run(cmd: list, cwd=None) -> None:
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed:\n{' '.join(map(str, cmd))}\n{res.stderr[-2000:]}")


def scene_durations(scenes: list[dict], words: list[dict]) -> list[float]:
    """Split the voiceover timeline between scenes, proportional to each scene's word count."""
    counts = [max(1, len(s["text"].split())) for s in scenes]
    total_script, n = sum(counts), len(words)
    end_time = words[-1]["end"] + 0.6
    bounds, acc = [0.0], 0
    for c in counts[:-1]:
        acc += c
        idx = min(n - 1, round(acc / total_script * n))
        bounds.append(words[idx]["start"])
    bounds.append(end_time)
    return [max(0.5, b - a) for a, b in zip(bounds, bounds[1:])]


# ── captions ───────────────────────────────────────────────────
def _ts(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def _clean(word: str) -> str:
    return word.replace("{", "").replace("}", "").replace("\\", "").upper()


def write_captions(words: list[dict], title: str, path) -> None:
    font, size, hi = V["font"], V["caption_size"], V["highlight_colour"]
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,7,3,2,40,40,560,1
Style: Title,{font},60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,0,0,3,18,0,8,80,80,230,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    end_all = words[-1]["end"] + 0.6
    lines.append(f"Dialogue: 1,{_ts(0)},{_ts(end_all)},Title,,0,0,0,,{_clean(title)}")

    # group words into short caption chunks, breaking after punctuation
    groups, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= V["words_per_caption"] or ends_with(w):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)

    for gi, g in enumerate(groups):
        g_end = groups[gi + 1][0]["start"] if gi + 1 < len(groups) else g[-1]["end"] + 0.4
        for wi, w in enumerate(g):
            start = w["start"] if wi else g[0]["start"]
            end = g[wi + 1]["start"] if wi + 1 < len(g) else g_end
            if end <= start:
                continue
            text = " ".join(
                (f"{{\\c{hi}\\fscx108\\fscy108}}{_clean(x['word'])}{{\\r}}" if j == wi else _clean(x["word"]))
                for j, x in enumerate(g))
            pop = "{\\fad(40,0)}" if wi == 0 else ""
            lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{pop}{text}")
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


# ── video ──────────────────────────────────────────────────────
def _segment(i: int, clip, dur: float, workdir) -> str:
    out = f"seg_{i:02d}.mp4"
    common = ["-t", f"{dur:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
              "-pix_fmt", "yuv420p", "-r", str(FPS), out]
    if clip:
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,"
              f"fps={FPS},eq=brightness=-0.05:saturation=1.12")
        cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(clip), "-vf", vf] + common
    else:
        c0, c1 = random.choice(GRADIENTS)
        src = f"gradients=s={W}x{H}:c0={c0}:c1={c1}:speed=0.015:r={FPS}:d={dur + 1:.2f}"
        cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", src] + common
    _run(cmd, cwd=workdir)
    return out


def render(scenes, durations, clips, audio_path, words, title, workdir, visual=None, mix=None) -> str:
    """Simple backup renderer. Uses the ready-made 3D picture track and sound mix when given."""
    log("Rendering video…")
    if visual:
        if Path(visual).resolve() != (workdir / "visual.mp4").resolve():
            shutil.copy(visual, workdir / "visual.mp4")
    else:
        segs = [_segment(i, c, d, workdir) for i, (c, d) in enumerate(zip(clips, durations))]
        (workdir / "segments.txt").write_text("".join(f"file '{s}'\n" for s in segs))
        _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "segments.txt", "-c", "copy", "visual.mp4"],
             cwd=workdir)
    if mix:
        audio_path = Path(mix)

    write_captions(words, title, workdir / "captions.ass")

    music = [] if mix else sorted(MUSIC_DIR.glob("*.mp3"))
    cmd = ["ffmpeg", "-y", "-i", "visual.mp4", "-i", str(audio_path)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(random.choice(music))]
        afilter = (f"[2:a]volume={V['music_volume']}[m];"
                   f"[1:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]")
        cmd += ["-filter_complex", f"[0:v]subtitles=captions.ass[v];{afilter},loudnorm=I=-14:TP=-1.5:LRA=7[ao]",
                "-map", "[v]", "-map", "[ao]"]
    else:
        cmd += ["-vf", "subtitles=captions.ass", "-af", "loudnorm=I=-14:TP=-1.5:LRA=7", "-map", "0:v", "-map", "1:a"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-g", str(FPS * 2), "-keyint_min", str(FPS * 2), "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart",
            "reel.mp4"]
    _run(cmd, cwd=workdir)
    log(f"Reel ready: {workdir / 'reel.mp4'}")
    return str(workdir / "reel.mp4")

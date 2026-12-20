"""Video editing with HyperFrames (HTML → video) and 3D shots with Three.js.

Flow:
  1. Every scene becomes a ready-to-use 1080x1920 clip:
       • "3d" scenes  → a Three.js model rendered by HyperFrames (hyperframes/lib/scenes3d.js)
       • "stock" ones → the Pexels clip, cropped/graded/trimmed with FFmpeg
       • nothing found → an animated gradient
  2. A HyperFrames project is written (index.html + compositions/captions.html):
     clips back to back, voice + music tracks, animated word-by-word captions,
     a title card and a progress bar, all driven by a GSAP timeline.
  3. `hyperframes check` lints it, `hyperframes render` turns it into an MP4,
     and FFmpeg does a final pass so every platform accepts the file.
The project folder is zipped too, so you can open and tweak it in HyperFrames before posting.
"""
import html
import json
import random
import shutil
import subprocess

from .config import CFG, MUSIC_DIR, ROOT, log
from .voice import ends_with

V = CFG["video"]
W, H, FPS = V["width"], V["height"], V["fps"]
HF_BIN = ROOT / "node_modules" / ".bin" / "hyperframes"
NODE = ROOT / "node_modules"
MODELS = ["planet", "atom", "dna", "molecule", "galaxy", "blackhole"]
GRADIENTS = [("0x0f2027", "0x2c5364"), ("0x141e30", "0x243b55"), ("0x1a2a6c", "0xb21f1f"),
             ("0x0b486b", "0xf56217"), ("0x3a1c71", "0xd76d77"), ("0x000428", "0x004e92")]


def _run(cmd, cwd=None, timeout=1800) -> str:
    res = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(map(str, cmd))}\n{(res.stderr or res.stdout)[-2500:]}")
    return res.stdout


def available() -> bool:
    return HF_BIN.exists() and (NODE / "three" / "build" / "three.module.js").exists()


def _copy_libs(dest) -> None:
    lib = dest / "assets" / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    shutil.copy(NODE / "three" / "build" / "three.module.js", lib)
    shutil.copy(NODE / "three" / "build" / "three.core.js", lib)
    shutil.copy(NODE / "gsap" / "dist" / "gsap.min.js", lib)
    shutil.copy(ROOT / "hyperframes" / "lib" / "scenes3d.js", lib)


# ── 1. clips ───────────────────────────────────────────────────
def render_3d(scene: dict, dur: float, out_mp4, workdir, seed: int) -> None:
    model = scene.get("model") if scene.get("model") in MODELS else "planet"
    colors = (scene.get("colors") or []) + ["#3a7bd5", "#ffb347"]
    params = {"color": colors[0], "accent": colors[1]}
    proj = workdir / f"model3d_{seed}"
    shutil.rmtree(proj, ignore_errors=True)
    _copy_libs(proj)
    opts = json.dumps({"width": W, "height": H, "duration": round(dur, 3), "template": model,
                       "seed": seed, "params": params})
    (proj / "index.html").write_text(f"""<!doctype html>
<html><head><meta charset="utf-8">
<style>html,body{{margin:0;background:#05060d}}#root{{position:relative;width:{W}px;height:{H}px;overflow:hidden}}
#c{{position:absolute;inset:0;width:100%;height:100%}}</style>
<script type="importmap">{{"imports":{{"three":"./assets/lib/three.module.js"}}}}</script>
<script src="assets/lib/gsap.min.js"></script>
</head><body>
<div id="root" data-composition-id="model3d" data-start="0" data-duration="{dur:.3f}" data-width="{W}" data-height="{H}">
  <canvas id="c" width="{W}" height="{H}"></canvas>
</div>
<script>
  window.__hf = window.__hf || {{}}; window.__hf.buildReady = window.__hf.buildReady || {{}};
  window.__hf.buildReady.model3d = new Promise((r) => (window.__model3dReady = r));
  let lastT = 0;
  window.addEventListener("hf-seek", (e) => {{ lastT = e.detail.time; if (window.__renderAt) window.__renderAt(lastT); }});
  const tl = gsap.timeline({{ paused: true }}); tl.to({{}}, {{ duration: {dur:.3f} }}, 0);
  window.__timelines = window.__timelines || {{}}; window.__timelines["model3d"] = tl;
</script>
<script type="module">
  import {{ build }} from "./assets/lib/scenes3d.js";
  const renderAt = build(document.getElementById("c"), {opts});
  window.__renderAt = renderAt; renderAt(lastT); window.__model3dReady();
</script>
</body></html>""", encoding="utf-8")
    log(f"Rendering 3D model '{model}' ({dur:.1f}s) with Three.js + HyperFrames…")
    _run([HF_BIN, "render", "--output", out_mp4, "--quality", "looks", "--fps", FPS], cwd=proj)


def prep_stock(clip, dur: float, out_mp4) -> None:
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,"
          f"fps={FPS},eq=brightness=-0.05:saturation=1.12")
    _run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", clip, "-t", f"{dur:.3f}", "-vf", vf, "-an",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", out_mp4])


def prep_still(png, dur: float, out_mp4) -> None:
    """A still frame of the SAME scene with a slow push-in: the backup when a 3D scene can't be rendered in time
    (far better than a different, generic world)."""
    n = max(2, int(round(dur * int(FPS))))
    vf = (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase:flags=lanczos,crop={W * 2}:{H * 2},"
          f"zoompan=z='min(1+0.10*on/{n},1.10)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps={FPS},"
          f"unsharp=5:5:0.8,setsar=1")
    _run(["ffmpeg", "-y", "-loop", "1", "-i", str(png), "-t", f"{dur:.3f}", "-vf", vf, "-an", "-c:v", "libx264",
          "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(out_mp4)])


def prep_gradient(dur: float, out_mp4, seed: int) -> None:
    c0, c1 = random.Random(seed).choice(GRADIENTS)
    src = f"gradients=s={W}x{H}:c0={c0}:c1={c1}:speed=0.015:r={FPS}:d={dur + 0.5:.2f}"
    _run(["ffmpeg", "-y", "-f", "lavfi", "-i", src, "-t", f"{dur:.3f}", "-c:v", "libx264",
          "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", out_mp4])


# ── 2. captions composition ────────────────────────────────────
def _groups(words: list[dict]) -> list[list[dict]]:
    groups, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= V["words_per_caption"] or ends_with(w):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def _label_els(labels: list[dict] | None, total: float) -> tuple[list[str], list[str]]:
    """Flat, sharp labels in a strip under the title, one at a time, popping in on their word."""
    els, tw = [], []
    for k, lb in enumerate(labels or []):
        s, e = max(0.0, float(lb["start"])), min(total, float(lb["end"]))
        if e - s < 0.3:
            continue
        c = lb.get("count")
        if c:
            whole = float(c[0]).is_integer() and float(c[1]).is_integer()
            fmt = (lambda v: f"{v:.0f}") if whole else (lambda v: f"{v:.1f}")
            body = (f'{html.escape(lb.get("prefix", ""))}<span id="lb{k}v">{fmt(c[0])}</span>'
                    f'{html.escape(lb.get("suffix", ""))}')
            tw.append(f'tl.fromTo("#lb{k}v", {{innerText: {c[0]}}}, {{innerText: {c[1]}, snap: {{innerText: '
                      f'{1 if whole else 0.1}}}, duration: {max(0.3, (e - s) * 0.7):.3f}, ease: "none", '
                      f'immediateRender: false}}, {s + 0.1:.3f});')
        else:
            body = html.escape(lb["text"])
        els.append(f'<div id="lb{k}" class="clip lb" data-start="{s:.3f}" data-duration="{e - s:.3f}" '
                   f'data-track-index="5"><div class="lbi" id="lb{k}i">{body}</div></div>')
        tw.append(f'tl.fromTo("#lb{k}i", {{opacity: 0, scale: 0.7, y: -12}}, '
                  f'{{opacity: 1, scale: 1, y: 0, duration: 0.22, ease: "back.out(2.4)"}}, {s:.3f});')
    return els, tw


def _title_lines(title: str, font_px: int = 54, width_px: int = 752) -> int:
    """How many lines the title card wraps to (uppercase Inter Black averages ~0.58 em per character)."""
    per_line = max(8, int(width_px / (0.58 * font_px)))
    lines, cur = 1, 0
    for w in str(title).upper().split():
        add = len(w) + (1 if cur else 0)
        if cur and cur + add > per_line:
            lines, cur = lines + 1, len(w)
        else:
            cur += add
    return lines


def captions_html(words: list[dict], title: str, total: float, labels: list[dict] | None = None) -> str:
    hi = V.get("highlight_hex", "#FFE500")
    label_top = 314 + 36 + int(round(_title_lines(title) * 54 * 1.1)) + 24   # always below the title, however long
    groups = _groups(words)
    els, tw = _label_els(labels, total)
    tw.append(f'tl.fromTo("#cap-title-in", {{opacity: 0, y: -40, scale: 0.9}}, '
              f'{{opacity: 1, y: 0, scale: 1, duration: 0.45, ease: "back.out(1.8)"}}, 0.15);')
    tw.append(f'tl.fromTo("#cap-prog-in", {{scaleX: 0}}, {{scaleX: 1, duration: {total:.3f}, ease: "none"}}, 0);')
    for gi, g in enumerate(groups):
        start = g[0]["start"]
        end = groups[gi + 1][0]["start"] if gi + 1 < len(groups) else min(total, g[-1]["end"] + 0.5)
        if end - start < 0.05:
            end = start + 0.05
        longest = max(len(w["word"]) for w in g)
        size = int(min(V["caption_size"] + 8, 1500 / max(8, longest * 1.1 + 2)))
        spans = " ".join(f'<span class="w" id="cg{gi}w{j}">{html.escape(w["word"].upper())}</span>'
                         for j, w in enumerate(g))
        els.append(f'<div id="cg{gi}" class="clip cg" data-start="{start:.3f}" data-duration="{end - start:.3f}" '
                   f'data-track-index="2"><div class="cgi" id="cg{gi}i" style="font-size:{size}px">{spans}</div></div>')
        tw.append(f'tl.fromTo("#cg{gi}i", {{opacity: 0, scale: 0.8, y: 24}}, '
                  f'{{opacity: 1, scale: 1, y: 0, duration: 0.14, ease: "back.out(2.2)"}}, {start:.3f});')
        for j, w in enumerate(g):
            ws, we = w["start"], (g[j + 1]["start"] if j + 1 < len(g) else end)
            tw.append(f'tl.fromTo("#cg{gi}w{j}", {{color: "#ffffff", scale: 1}}, '
                      f'{{color: "{hi}", scale: 1.12, duration: 0.06, immediateRender: false}}, {ws:.3f});')
            if j + 1 < len(g):
                tw.append(f'tl.to("#cg{gi}w{j}", {{color: "#ffffff", scale: 1, duration: 0.06}}, {we:.3f});')
    return f"""<template>
  <style>
    #root {{ position: absolute; inset: 0; font-family: "Inter", sans-serif; }}
    /* 9:16 safe zone (1080x1920): everything stays inside x 108-972, y 288-1536, clear of the app's buttons */
    #cap-title {{ position: absolute; left: 0; right: 0; top: 314px; display: flex; justify-content: center; z-index: 3; }}
    #cap-title-in {{ max-width: 820px; padding: 18px 34px; border-radius: 22px; background: rgba(0,0,0,0.62);
      color: #fff; font-weight: 900; font-size: 54px; line-height: 1.1; text-align: center; text-transform: uppercase;
      letter-spacing: 0.5px; }}
    #cap-prog {{ position: absolute; left: 108px; right: 108px; top: 290px; height: 10px; border-radius: 5px;
      overflow: hidden; background: rgba(255,255,255,0.22); z-index: 3; }}
    #cap-prog-in {{ width: 100%; height: 100%; background: {hi}; transform-origin: 0 50%; }}
    .cg {{ position: absolute; left: 0; right: 0; top: 1290px; display: flex; justify-content: center; z-index: 4; }}
    .cgi {{ max-width: 860px; text-align: center; font-weight: 900; line-height: 1.05; color: #fff;
      -webkit-text-stroke: 14px #000; paint-order: stroke fill; text-shadow: 0 8px 18px rgba(0,0,0,0.55);
      background: rgba(8, 12, 24, 0.42); border-radius: 30px; padding: 14px 26px; }}   /* readable on any background */
    .w {{ display: inline-block; margin: 0 10px; }}
    /* labels: a strip just under the title (y 432-560), flat and sharp, one at a time */
    .lb {{ position: absolute; left: 0; right: 0; top: {label_top}px; display: flex; justify-content: center; z-index: 4; }}
    .lbi {{ max-width: 820px; padding: 14px 32px; border-radius: 20px; background: {hi}; color: #111;
      font-weight: 900; font-size: 58px; line-height: 1.08; text-align: center; letter-spacing: 0.3px;
      box-shadow: 0 10px 26px rgba(0,0,0,0.45); }}
  </style>
  <div id="root" data-composition-id="captions" data-width="{W}" data-height="{H}">
    <div id="cap-title" class="clip" data-start="0" data-duration="{total:.3f}" data-track-index="1"><div id="cap-title-in">{html.escape(title)}</div></div>
    <div id="cap-prog" class="clip" data-start="0" data-duration="{total:.3f}" data-track-index="1"><div id="cap-prog-in"></div></div>
    {chr(10).join('    ' + e for e in els)}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    {chr(10).join('    ' + t for t in tw)}
    window.__timelines = window.__timelines || {{}};
    window.__timelines["captions"] = tl;
  </script>
</template>
"""


# ── 3. main edit ───────────────────────────────────────────────
def render(scenes, durations, clips, audio_path, words, title, workdir, visual=None, mix=None) -> str:
    """visual = ready-made picture track (3D scenes + transitions); mix = voice + music + sound effects.
    Without them it falls back to the older one-clip-per-scene edit."""
    proj = workdir / "video-project"
    shutil.rmtree(proj, ignore_errors=True)
    (proj / "compositions").mkdir(parents=True)
    assets = proj / "assets"
    _copy_libs(proj)
    total = round(sum(durations), 3)
    vstyle = f'style="position:absolute;left:0;top:0;width:{W}px;height:{H}px;object-fit:cover;z-index:1"'

    used3d, vids, t = 0, [], 0.0
    if visual:
        shutil.copy(visual, assets / "visual.mp4")
        vids.append(f'<video id="visual" class="clip" data-start="0" data-duration="{total:.3f}" data-track-index="0" '
                    f'src="assets/visual.mp4" muted playsinline {vstyle}></video>')
        used3d = len(scenes)
    else:
        max3d = V.get("max_3d_scenes", 2)
        for i, (scene, dur, clip) in enumerate(zip(scenes, durations, clips)):
            out = assets / f"scene{i:02d}.mp4"
            done = False
            if scene.get("visual_type") == "3d" and used3d < max3d:
                try:
                    render_3d(scene, dur, out, workdir, seed=i + 1)
                    used3d += 1
                    done = True
                except Exception as e:
                    log(f"3D render failed, using stock/gradient instead: {e}")
            if not done:
                prep_stock(clip, dur, out) if clip else prep_gradient(dur, out, seed=i)
            vids.append(f'<video id="scene{i:02d}" class="clip" data-start="{t:.3f}" data-duration="{dur:.3f}" '
                        f'data-track-index="0" src="assets/scene{i:02d}.mp4" muted playsinline {vstyle}></video>')
            t += dur

    if mix:
        shutil.copy(mix, assets / "mix.wav")
        audio = [f'<audio id="mix" class="clip" data-start="0" data-duration="{total:.3f}" data-track-index="3" '
                 f'data-volume="1" src="assets/mix.wav"></audio>']
    else:
        shutil.copy(audio_path, assets / "voice.mp3")
        audio = [f'<audio id="voice" class="clip" data-start="0" data-duration="{total:.3f}" data-track-index="3" '
                 f'data-volume="1" src="assets/voice.mp3"></audio>']
        music = sorted(MUSIC_DIR.glob("*.mp3"))
        if music:
            shutil.copy(random.choice(music), assets / "music.mp3")
            audio.append(f'<audio id="music" class="clip" data-start="0" data-duration="{total:.3f}" data-track-index="4" '
                         f'data-volume="{V["music_volume"]}" data-fade-in="0.5" data-fade-out="1.5" src="assets/music.mp3"></audio>')

    try:
        labels = json.loads((workdir / "labels.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        labels = []
    (proj / "compositions" / "captions.html").write_text(captions_html(words, title, total, labels), encoding="utf-8")
    nl = "\n    "
    (proj / "index.html").write_text(f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
  <script src="assets/lib/gsap.min.js"></script>
  <style>html, body {{ margin: 0; background: #000; }}</style>
</head>
<body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="{total:.3f}" data-width="{W}" data-height="{H}">
    {nl.join(vids)}
    <div id="captions" data-composition-id="captions" data-composition-src="compositions/captions.html"
         data-start="0" data-duration="{total:.3f}" data-track-index="1" data-track-kind="captions"
         data-width="{W}" data-height="{H}" style="z-index:5"></div>
    {nl.join(audio)}
  </div>
  <script>
    window.__timelines = window.__timelines || {{}};
    window.__timelines["main"] = gsap.timeline({{ paused: true }});
  </script>
</body>
</html>
""", encoding="utf-8")

    # lint (report only), render, then a final encode every platform accepts
    try:
        rep = json.loads(_run([HF_BIN, "check", "--json"], cwd=proj, timeout=600))
        lint = rep.get("lint", {})
        log(f"HyperFrames check: {lint.get('errorCount', 0)} errors, {lint.get('warningCount', 0)} warnings")
        for f in lint.get("findings", [])[:8]:
            log(f"  - {f.get('severity')}: {f.get('rule') or f.get('code')} {str(f.get('message'))[:120]}")
    except Exception as e:
        log(f"HyperFrames check skipped: {str(e)[:200]}")

    log("Editing the reel with HyperFrames…")
    raw = workdir / "hyperframes_render.mp4"
    _run([HF_BIN, "render", "--output", raw, "--quality", "looks", "--fps", FPS], cwd=proj)
    final = workdir / "reel.mp4"
    _run(["ffmpeg", "-y", "-i", raw, "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
          "-g", FPS * 2, "-keyint_min", FPS * 2, "-sc_threshold", "0",
          "-af", "loudnorm=I=-14:TP=-1.5:LRA=7", "-c:a", "aac", "-b:a", "192k",
          "-ar", "48000", "-ac", "2", "-movflags", "+faststart", final])
    raw.unlink(missing_ok=True)

    # editable project for HyperFrames (without the big shared libraries' duplicates)
    shutil.make_archive(str(workdir / "video-project"), "zip", proj)
    log(f"Reel ready: {final}  ({used3d} 3D shot(s){', transitions + sound design' if visual else ''})")
    return str(final)

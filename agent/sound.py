"""Sound design: sound effects + a music bed, mixed under the voice.

Everything is synthesised here with numpy, so it is royalty-free and needs no downloads:
  • SFX: whoosh (scene transitions), tick (camera cuts inside a scene), impact (hook), pop, ding, sparkle, riser
  • Music bed: a short original track in one of 4 moods (upbeat, chill, epic, mysterious),
    in a random key, generated fresh for every reel. Your own .mp3 files in assets/music
    are used instead if you add some.
The music automatically ducks (about 9 dB quieter) whenever the narrator speaks, with a fast 15 ms
attack and a smooth 200 ms recovery.
"""
import random
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import CFG, MUSIC_DIR, log

SR = 48000
A = CFG.get("audio", {})


def _t(dur: float) -> np.ndarray:
    return np.arange(int(dur * SR)) / SR


def _lowpass(x: np.ndarray, cutoff) -> np.ndarray:
    """One-pole low-pass; cutoff can be a number or an array (sweeps)."""
    cutoff = np.broadcast_to(np.asarray(cutoff, dtype=float), x.shape)
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):  # short sounds only, so a plain loop is fine
        acc = (1 - a[i]) * x[i] + a[i] * acc
        y[i] = acc
    return y


def _lp_fast(x: np.ndarray, cutoff: float) -> np.ndarray:
    """Fixed-cutoff low-pass via FFT (fast for long signals)."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    X *= 1 / np.sqrt(1 + (f / cutoff) ** 4)
    return np.fft.irfft(X, len(x))


# ── sound effects ───────────────────────────────────────────────
def sfx(kind: str, rnd: np.random.Generator) -> np.ndarray:
    if kind == "whoosh":
        d = 0.6; t = _t(d); x = rnd.standard_normal(len(t))
        sweep = 300 + 5000 * np.sin(np.pi * t / d) ** 2
        y = _lowpass(x, sweep) - _lowpass(x, 150)
        return y * np.sin(np.pi * t / d) ** 2 * 0.9
    if kind == "impact":
        d = 1.3; t = _t(d)
        f = 35 + 75 * np.exp(-t * 9)
        sub = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 3.2)
        noise = _lowpass(rnd.standard_normal(len(t)), 900) * np.exp(-t * 14) * 2.5
        return np.tanh((sub * 1.4 + noise) * 1.5) * 0.9
    if kind == "pop":
        d = 0.14; t = _t(d); f = 300 + 700 * np.exp(-t * 40)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 30) * 0.8
    if kind == "ding":
        d = 1.8; t = _t(d); base = 1046.5
        y = sum(a * np.sin(2 * np.pi * base * m * t) * np.exp(-t * k) for m, a, k in ((1, 1, 2.2), (2.76, 0.35, 4), (5.4, 0.15, 7)))
        return y * 0.5 * np.minimum(1, t * 400)
    if kind == "sparkle":
        out = np.zeros(int(0.75 * SR))
        for i, m in enumerate((84, 88, 91, 96, 100)):
            t = _t(0.25); f = 440 * 2 ** ((m - 69) / 12)
            s = np.sin(2 * np.pi * f * t) * np.exp(-t * 18) * 0.35
            o = int(i * 0.07 * SR); out[o:o + len(s)] += s[: len(out) - o]
        return out
    if kind == "tick":            # soft, short swish for a camera cut inside a scene
        d = 0.22; t = _t(d); x = rnd.standard_normal(len(t))
        y = _lowpass(x, 1800 + 4000 * np.sin(np.pi * t / d)) - _lowpass(x, 400)
        return y * np.sin(np.pi * t / d) ** 3 * 0.8
    if kind == "riser":
        d = 1.4; t = _t(d); x = rnd.standard_normal(len(t))
        y = _lowpass(x, 200 + 7000 * (t / d) ** 2) * 0.6
        y += np.sin(2 * np.pi * np.cumsum(200 + 1000 * (t / d) ** 2) / SR) * 0.25
        return y * (t / d) ** 2 * 0.8
    return np.zeros(1)


SFX_GAIN = {'tick': 0.09, 'whoosh': 0.136, 'impact': 0.131, 'pop': 0.288, 'ding': 0.183, 'sparkle': 0.314, 'riser': 0.213}  # tuned so effects sit a few dB under the voice


def sfx_track(total: float, boundaries: list[float], scenes: list[dict], seed: int) -> np.ndarray:
    rnd = np.random.default_rng(seed)
    track = np.zeros((int((total + 2) * SR), 2))
    vol = float(A.get("sfx_volume", 1.0))

    def place(kind: str, at: float, pan: float = 0.0):
        s = sfx(kind, rnd) * SFX_GAIN.get(kind, 0.25) * vol
        i = max(0, int(at * SR))
        n = min(len(s), len(track) - i)
        if n <= 0:
            return
        if kind == "whoosh":  # sweep left → right
            p = np.linspace(-0.7, 0.7, n)
        else:
            p = np.full(n, pan)
        track[i:i + n, 0] += s[:n] * np.sqrt((1 - p) / 2) * 1.41
        track[i:i + n, 1] += s[:n] * np.sqrt((1 + p) / 2) * 1.41

    place("impact", 0.02)                       # punch on the hook
    for b in boundaries:                        # whoosh on every transition
        place("whoosh", b - 0.32)
    starts = [0.0] + list(boundaries)
    for sc in scenes:                           # soft tick on every camera cut inside a scene
        for c in sc.get("_cuts") or []:
            place("tick", float(c) - 0.1, pan=rnd.uniform(-0.25, 0.25))
    for i, sc in enumerate(scenes):
        kind = sc.get("sfx")
        if kind in ("pop", "ding", "sparkle", "impact") and i > 0:
            place(kind, starts[i] + 0.18, pan=rnd.uniform(-0.3, 0.3))
        elif kind == "riser" and i + 1 < len(starts):
            place("riser", starts[i + 1] - 1.45)
    if not scenes or scenes[-1].get("sfx") in (None, "", "none"):
        place("ding", starts[-1] + 0.25)        # gentle "done" on the call to action
    return track


# ── music bed ───────────────────────────────────────────────────
MOODS = {
    "upbeat":     dict(bpm=112, minor=False, prog=[0, 7, 9, 5], drums="full", arp=16),
    "chill":      dict(bpm=86,  minor=False, prog=[0, 9, 5, 7], drums="soft", arp=8),
    "epic":       dict(bpm=94,  minor=True,  prog=[0, 8, 3, 10], drums="toms", arp=0),
    "mysterious": dict(bpm=78,  minor=True,  prog=[0, 5, 8, 7], drums="pulse", arp=8),
}


def _freq(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def _chord(root: int, minor_key: bool, degree: int) -> list[int]:
    scale = [0, 2, 3, 5, 7, 8, 10] if minor_key else [0, 2, 4, 5, 7, 9, 11]
    # find the scale step for this degree (semitones from key root) and stack thirds in key
    steps = [s % 12 for s in scale]
    idx = steps.index(degree % 12) if degree % 12 in steps else 0
    notes = [scale[(idx + k) % 7] + 12 * ((idx + k) // 7) for k in (0, 2, 4, 6)]
    return [root + n for n in notes]


def music_bed(total: float, mood: str, seed: int) -> np.ndarray:
    rnd = np.random.default_rng(seed + 991)
    cfg = MOODS.get(mood, MOODS["chill"])
    root = 48 + int(rnd.integers(0, 8))           # C3..G3
    beat = 60 / cfg["bpm"]; bar = beat * 4
    n = int((total + 2) * SR)
    pad, bass, arp, drums = (np.zeros(n) for _ in range(4))

    def add(buf, sig, at):
        i = int(at * SR); k = min(len(sig), n - i)
        if k > 0:
            buf[i:i + k] += sig[:k]

    bars = int(np.ceil((total + 2) / bar))
    for b in range(bars):
        deg = cfg["prog"][b % len(cfg["prog"])]
        notes = _chord(root, cfg["minor"], deg)
        t = _t(bar + 0.4)
        env = np.minimum(1, t / 0.35) * np.minimum(1, np.maximum(0, (bar + 0.4 - t) / 0.4))
        for m in notes[:4]:
            f = _freq(m + 12)
            for det in (-0.12, 0.12):  # two slightly detuned soft saws
                ff = f * 2 ** (det / 12)
                wave = sum(np.sin(2 * np.pi * ff * h * t) / h for h in range(1, 6))
                add(pad, wave * env * 0.035, b * bar)
        # bass on beats 1 and 3
        for k in (0, 2):
            t = _t(beat * 1.6); f = _freq(notes[0] - 12)
            add(bass, (np.sin(2 * np.pi * f * t) + 0.25 * np.sin(4 * np.pi * f * t)) * np.exp(-t * 2.2) * 0.32, b * bar + k * beat)
        # arpeggio
        if cfg["arp"]:
            step = bar / cfg["arp"]
            for s in range(cfg["arp"]):
                if cfg["arp"] == 8 and rnd.random() < 0.25:
                    continue
                m = notes[[0, 1, 2, 3, 2, 1][s % 6]] + 24
                t = _t(0.35); f = _freq(m)
                add(arp, (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t)) * np.exp(-t * 11) * 0.09, b * bar + s * step)
        # drums
        for k in range(4):
            at = b * bar + k * beat
            if cfg["drums"] in ("full", "soft") and k in (0, 2):
                t = _t(0.4); f = 45 + 110 * np.exp(-t * 30)
                add(drums, np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9) * (0.55 if cfg["drums"] == "full" else 0.35), at)
            if cfg["drums"] == "full" and k in (1, 3):
                t = _t(0.2); x = rnd.standard_normal(len(t))
                add(drums, (x - _lp_fast(x, 1200)) * np.exp(-t * 22) * 0.16, at)
            if cfg["drums"] in ("full", "soft"):
                for h in (0, 0.5):
                    t = _t(0.05); x = rnd.standard_normal(len(t))
                    add(drums, (x - _lp_fast(x, 7000)) * np.exp(-t * 90) * (0.06 if cfg["drums"] == "full" else 0.035), at + h * beat)
            if cfg["drums"] == "toms" and k == 0:
                t = _t(0.7); f = 60 + 60 * np.exp(-t * 12)
                add(drums, np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 5) * 0.5, at)
            if cfg["drums"] == "pulse" and k % 2 == 0:
                t = _t(0.3); f = _freq(root - 12)
                add(drums, np.sin(2 * np.pi * f * t) * np.exp(-t * 10) * 0.25, at)
    pad = _lp_fast(pad, 2400)
    mix = pad + bass + arp + drums
    mix /= max(1e-6, np.abs(mix).max()) / 0.8
    t = _t(len(mix) / SR)
    mix *= np.minimum(1, t / 1.0) * np.clip((total + 0.3 - t) / 2.0, 0, 1)  # fade in / fade out
    return np.stack([mix, mix], axis=1)


# ── final mix ───────────────────────────────────────────────────
# Music ducking under the voice: tuned so the music drops ~9 dB while she speaks (measured on speech at
# typical TTS level), reacts within 15 ms and recovers smoothly over 200 ms.
_D = {"threshold": 0.035, "ratio": 3.5, "attack": 15, "release": 200, **(A.get("duck") or {})}
DUCK = (f"threshold={_D['threshold']}:ratio={_D['ratio']}:attack={_D['attack']}:release={_D['release']}:makeup=1")


def build_mix(voice_path, total: float, boundaries: list[float], scenes: list[dict], mood: str,
              workdir: Path, seed: int = 1) -> Path:
    """Returns workdir/mix.wav = voice + ducked music + sound effects."""
    music_mode = A.get("music", "generate")
    music_wav = workdir / "music.wav"
    own = sorted(MUSIC_DIR.glob("*.mp3"))
    if music_mode != "none" and own:
        log(f"Music: your track {own[0].name}")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(random.Random(seed).choice(own)),
                        "-t", f"{total:.2f}", "-af", f"afade=t=in:d=1,afade=t=out:st={max(0, total - 2):.2f}:d=2",
                        "-ar", str(SR), "-ac", "2", str(music_wav)], check=True)
    elif music_mode != "none":
        log(f"Music: generating an original '{mood}' bed")
        sf.write(music_wav, music_bed(total, mood, seed), SR)
    else:
        sf.write(music_wav, np.zeros((int(total * SR), 2)), SR)

    sfx_wav = workdir / "sfx.wav"
    if A.get("sfx", True):
        sf.write(sfx_wav, np.clip(sfx_track(total, boundaries, scenes, seed), -1, 1), SR)
    else:
        sf.write(sfx_wav, np.zeros((int(total * SR), 2)), SR)

    out = workdir / "mix.wav"
    mv = float(A.get("music_volume", 0.22))
    fc = (f"[0:a]aformat=sample_rates={SR}:channel_layouts=stereo,apad,asplit=2[v1][v2];"
          f"[1:a]aformat=sample_rates={SR}:channel_layouts=stereo,volume={mv}[mus];"
          f"[mus][v2]sidechaincompress={DUCK}[duck];"
          f"[2:a]aformat=sample_rates={SR}:channel_layouts=stereo[fx];"
          f"[v1][duck][fx]amix=inputs=3:normalize=0:duration=first,alimiter=limit=0.95")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(voice_path), "-i", str(music_wav), "-i", str(sfx_wav),
                    "-filter_complex", fc, "-t", f"{total:.3f}", "-ar", str(SR), "-ac", "2", str(out)], check=True)
    log("Sound mix ready: voice + ducked music (~9 dB) + sound effects")
    return out

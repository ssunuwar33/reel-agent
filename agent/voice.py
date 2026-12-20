"""Step 4a — turn the script into a voiceover, with the time every word is spoken (for captions)."""
import asyncio
import base64
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import requests

from .config import CFG, ROOT, log

ELEVEN_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps"


def _words_from_chars(chars, starts, ends) -> list[dict]:
    words, cur, w_start, w_end = [], "", None, None
    for ch, s, e in zip(chars, starts, ends):
        if ch.isspace():
            if cur:
                words.append({"word": cur, "start": w_start, "end": w_end})
            cur, w_start = "", None
            continue
        if w_start is None:
            w_start = s
        cur += ch
        w_end = e
    if cur:
        words.append({"word": cur, "start": w_start, "end": w_end})
    return words


def _elevenlabs(text: str, out_path, model: str) -> list[dict]:
    v = CFG["voice"]
    r = requests.post(
        ELEVEN_URL.format(voice=v["elevenlabs_voice_id"]),
        params={"output_format": "mp3_44100_128"},
        headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]},
        json={
            "text": text,
            "model_id": model,
            "voice_settings": {
                "stability": v["stability"],
                "similarity_boost": v["similarity_boost"],
                "style": v["style"],
                "use_speaker_boost": True,
                "speed": v["speed"],
            },
        },
        timeout=180,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"ElevenLabs {r.status_code}: {r.text[:400]}")
    data = r.json()
    out_path.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("alignment") or data.get("normalized_alignment")
    if not al:
        raise RuntimeError("ElevenLabs returned no timestamps")
    return _words_from_chars(al["characters"], al["character_start_times_seconds"],
                             al["character_end_times_seconds"])


async def _edge_async(text: str, out_path, voice: str) -> list[dict]:
    import edge_tts
    v = CFG["voice"]
    comm = edge_tts.Communicate(text, voice, rate=v.get("edge_rate", "+0%"), pitch=v.get("edge_pitch", "+0Hz"),
                                boundary="WordBoundary")
    words = []
    with open(out_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 1e7
                words.append({"word": chunk["text"], "start": s, "end": s + chunk["duration"] / 1e7})
    return words


def _kokoro(text: str, out_path) -> list[dict]:
    """Free voice that runs on the machine itself (Kokoro, via HyperFrames). Each sentence is voiced
    separately; word times inside a sentence are spread over the measured speech by word length."""
    import numpy as np
    import soundfile as sf

    hf = ROOT / "node_modules" / ".bin" / "hyperframes"
    v = CFG["voice"]
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
    words, chunks, t, sr = [], [], 0.25, 24000
    with tempfile.TemporaryDirectory() as tmp:
        for i, sent in enumerate(sentences):
            wav = Path(tmp) / f"s{i}.wav"
            txt = Path(tmp) / f"s{i}.txt"
            txt.write_text(sent, encoding="utf-8")
            res = subprocess.run([str(hf), "tts", "--text-file", str(txt), "--voice",
                                  v.get("kokoro_voice", "af_heart"), "--speed", str(v.get("kokoro_speed", 1.05)),
                                  "--output", str(wav), "--json"], capture_output=True, text=True, timeout=600)
            if res.returncode != 0:
                raise RuntimeError(f"Kokoro TTS failed: {(res.stdout + res.stderr)[-400:]}")
            audio, sr = sf.read(wav, dtype="float32")
            if audio.ndim > 1:
                audio = audio.mean(axis=1)
            loud = np.flatnonzero(np.abs(audio) > max(1e-4, np.abs(audio).max() * 0.06))
            a, b = (loud[0], loud[-1]) if len(loud) else (0, len(audio) - 1)
            audio = audio[max(0, a - int(0.03 * sr)): b + int(0.06 * sr)]
            speech = len(audio) / sr
            toks = sent.split()
            weights = [len(re.sub(r"[^\w]", "", w)) + 1.5 + (1.2 if w[-1] in ",;:" else 0) for w in toks]
            total_w, acc = sum(weights), 0.0
            for w, wt in zip(toks, weights):
                start = t + 0.03 + speech * acc / total_w
                acc += wt
                words.append({"word": w, "start": round(start, 3), "end": round(t + speech * acc / total_w, 3)})
            chunks.append(audio)
            gap = 0.28 if sent[-1] in ".!?" else 0.12
            chunks.append(np.zeros(int(gap * sr), dtype="float32"))
            t += speech + gap
        lead = np.zeros(int(0.25 * sr), dtype="float32")
        full = Path(tmp) / "full.wav"
        sf.write(full, np.concatenate([lead] + chunks), sr)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(full), "-c:a", "libmp3lame", "-b:a", "160k",
                        str(out_path)], check=True)
    return words


def synthesize(text: str, out_path, free_only: bool = False) -> list[dict]:
    """ElevenLabs (best) → free Microsoft Edge voice → free Kokoro voice. Falls through on any failure."""
    v = CFG["voice"]
    if not free_only and v["provider"] == "elevenlabs" and os.environ.get("ELEVENLABS_API_KEY"):
        try:
            log(f"Generating voice with ElevenLabs ({v['elevenlabs_model']})…")
            return _elevenlabs(text, out_path, v["elevenlabs_model"])
        except RuntimeError as e:
            if v["elevenlabs_model"] != v["fallback_model"]:
                log(f"{e} → retrying with {v['fallback_model']}")
                try:
                    return _elevenlabs(text, out_path, v["fallback_model"])
                except RuntimeError as e2:
                    log(f"ElevenLabs failed: {e2} → using a free voice")
            else:
                log(f"ElevenLabs failed: {e} → using a free voice")
    if v["provider"] != "kokoro":
        try:
            log(f"Generating voice with free Edge TTS ({v['edge_voice']})…")
            words = asyncio.run(_edge_async(text, out_path, v["edge_voice"]))
            if words:
                return words
        except Exception as e:
            log(f"Edge TTS unavailable ({str(e)[:120]}) → using Kokoro")
    log(f"Generating voice with free Kokoro ({v.get('kokoro_voice', 'af_heart')})…")
    return _kokoro(text, out_path)


def ends_with(w: dict) -> str:
    """The punctuation after a spoken word ("." "," "?"…), from the voice's own text or the script."""
    m = re.search(r"[.,!?;:]+$", str(w.get("word", "")).rstrip())
    return m.group(0) if m else str(w.get("punct", ""))


def restore_punctuation(words: list[dict], text: str) -> list[dict]:
    """Some voices give their words without punctuation, so captions ran two sentences together and the
    pause before "But" never happened. Each word gets the punctuation that follows it in the script."""
    norm = lambda s: re.sub(r"[^\w]", "", str(s).lower())          # noqa: E731
    tokens = [(norm(t), (re.search(r"[.,!?;:]+[\"')\]]*$", t) or [""])[0]) for t in str(text).split()]
    j = 0
    for w in words:
        nw = norm(w.get("word"))
        for k in range(j, min(j + 4, len(tokens))):          # tolerate a skipped or merged word
            if tokens[k][0] == nw or (nw and tokens[k][0].startswith(nw)):
                p = re.sub(r"[^.,!?;:]", "", tokens[k][1])
                if p and not ends_with(w):
                    w["punct"] = p
                j = k + 1
                break
    return words


def add_turn_pauses(audio_path, words: list[dict]) -> list[dict]:
    """Adds a short silence before a turn in the story ("Instead," / "But" opening a sentence) to build a
    beat of tension, and shifts every later word's timing so pictures and captions stay in sync."""
    a = CFG.get("audio", {})
    pause = float(a.get("turn_pause", 0.25))
    turn_words = {w.lower() for w in a.get("turn_words", ["instead", "but"])}
    if pause <= 0 or not words:
        return words
    spots = []
    for i in range(1, len(words)):
        bare = re.sub(r"[^\w']", "", words[i]["word"]).lower()
        if bare in turn_words and ends_with(words[i - 1])[-1:] in (".", "!", "?"):
            spots.append(i)
    if not spots:
        return words
    import numpy as np
    import soundfile as sf
    audio_path = Path(audio_path)
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "in.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(audio_path), str(raw)], check=True)
        x, sr = sf.read(raw, always_2d=True)
        pieces, last, out = [], 0, [dict(w) for w in words]
        for i in spots:
            cut = int(round((words[i - 1]["end"] + words[i]["start"]) / 2 * sr))
            cut = max(last, min(cut, len(x)))
            pieces += [x[last:cut], np.zeros((int(pause * sr), x.shape[1]))]
            last = cut
        pieces.append(x[last:])
        for k, i in enumerate(spots):
            for w in out[i:(spots[k + 1] if k + 1 < len(spots) else len(out))]:
                w["start"] = round(w["start"] + pause * (k + 1), 3)
                w["end"] = round(w["end"] + pause * (k + 1), 3)
        mixed = Path(tmp) / "out.wav"
        sf.write(mixed, np.concatenate(pieces), sr)
        enc = ["-c:a", "libmp3lame", "-q:a", "2"] if audio_path.suffix.lower() == ".mp3" else []
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mixed), *enc, str(audio_path)], check=True)
    log(f"Added a {pause:.2f}s pause before {len(spots)} turn(s): "
        + ", ".join(repr(words[i]['word']) for i in spots))
    return out

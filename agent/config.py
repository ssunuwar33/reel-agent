"""Loads config.yaml once and exposes paths used everywhere."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
CACHE = ROOT / "cache"
MEMORY_FILE = ROOT / "memory" / "history.json"
MUSIC_DIR = ROOT / "assets" / "music"

with open(ROOT / "config.yaml", encoding="utf-8") as f:
    CFG = yaml.safe_load(f)


def log(msg: str) -> None:
    print(f"▶ {msg}", flush=True)
    if OUT.exists():                       # also kept in out/run.log, so the final check can read what happened
        try:
            with open(OUT / "run.log", "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except OSError:
            pass

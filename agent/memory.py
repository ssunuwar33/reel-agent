"""The agent's long-term memory: every topic it has made, and what happened to it."""
import json
from datetime import date

from .config import MEMORY_FILE


def load() -> list:
    if MEMORY_FILE.exists():
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8") or "[]")
    return []


def save(history: list) -> None:
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    MEMORY_FILE.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")


def recent_topics(n: int = 120) -> list[str]:
    return [h["topic"] for h in load()[-n:] if h.get("topic")]


def add(entry: dict) -> None:
    history = load()
    history.append({"date": date.today().isoformat(), **entry})
    save(history)


def update(release_tag: str, **changes) -> dict | None:
    history = load()
    for h in reversed(history):
        if h.get("release_tag") == release_tag:
            for k, v in changes.items():
                if isinstance(v, dict) and isinstance(h.get(k), dict):
                    h[k].update(v)
                else:
                    h[k] = v
            save(history)
            return h
    return None


def find(release_tag: str) -> dict | None:
    return next((h for h in reversed(load()) if h.get("release_tag") == release_tag), None)

"""The AI 'brain' used by every agent role. Three providers, one switch in config.yaml (ai.provider):

  • claude_code (YOUR CLAUDE PRO/MAX PLAN, no API fees)  Claude Code run headless with a 1-year
                   token from `claude setup-token`. Key: CLAUDE_CODE_OAUTH_TOKEN. Uses your plan's
                   usage limits (shared with your normal Claude chats). Has live web search.

  • gemini (FREE)  Google AI Studio free tier. Key: GEMINI_API_KEY (no credit card needed).
                   Tries a list of models; on quota errors it waits / falls back to the next one.
                   Uses Google Search grounding when the free tier allows it, otherwise answers
                   from the free trend feed + its own knowledge.
  • claude (PAID)  Anthropic API with live web search. Key: ANTHROPIC_API_KEY. Best quality.
"""
import json
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import time

import requests

from .config import CFG, log

AI = CFG.get("ai", {})
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class AIError(RuntimeError):
    pass


# ── token usage, per step ──────────────────────────────────────
USAGE: list[dict] = []     # one entry per AI call
_STEP = "other"


def set_step(name: str) -> None:
    """Label the following AI calls (research, writing, review, rewrite, director, director-fix, strategy…)."""
    global _STEP
    _STEP = name


def _record(prov: str, inp=0, out=0, cache_read=0, cache_write=0, searches=0, api_usd=0.0) -> None:
    e = {"step": _STEP, "provider": prov, "input": int(inp or 0), "output": int(out or 0),
         "cache_read": int(cache_read or 0), "cache_write": int(cache_write or 0), "searches": int(searches or 0),
         "api_usd": float(api_usd or 0)}
    USAGE.append(e)
    total_in = e["input"] + e["cache_read"] + e["cache_write"]
    who = ""
    if prov == "claude_code":
        m, ef = agent_setting()
        who = f" — {m.replace('claude-', '')}{', ' + ef + ' effort' if ef else ''}"
        e["model"], e["effort"] = m, ef
    log(f"Tokens [{_STEP}] {total_in:,} in ({e['cache_read']:,} from cache) · {e['output']:,} out{who}")


def usage_summary() -> dict:
    """{"steps": {step: {...}}, "total": {...}} for everything recorded since the last reset."""
    keys = ("input", "output", "cache_read", "cache_write", "searches", "api_usd")
    steps: dict = {}
    for e in USAGE:
        s_ = steps.setdefault(e["step"], {k: 0 for k in keys} | {"calls": 0})
        s_["calls"] += 1
        for k in keys:
            s_[k] += e[k]
    total = {k: sum(v[k] for v in steps.values()) for k in keys + ("calls",)}
    for d in list(steps.values()) + [total]:
        d["all_in"] = d["input"] + d["cache_read"] + d["cache_write"]
        d["api_usd"] = round(d["api_usd"], 4)
    return {"steps": steps, "total": total}


def reset_usage() -> None:
    USAGE.clear()


def provider() -> str:
    p = AI.get("provider", "auto")
    if p == "auto":  # use the best brain you've connected
        if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
            return "claude_code"
        if os.environ.get("ANTHROPIC_API_KEY"):
            return "claude"
        return "gemini"
    if p == "claude_code" and not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") and os.environ.get("GEMINI_API_KEY"):
        log("No CLAUDE_CODE_OAUTH_TOKEN — using free Gemini instead")
        return "gemini"
    if p == "claude" and not os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("GEMINI_API_KEY"):
        log("No ANTHROPIC_API_KEY — using free Gemini instead")
        return "gemini"
    return p


# ── Claude (paid) ──────────────────────────────────────────────
_claude = None


def _ask_claude(system: str, prompt: str, web_search: bool, max_tokens: int, images=None) -> str:
    global _claude
    import anthropic
    if _claude is None:
        _claude = anthropic.Anthropic()
    c = AI.get("claude", {})
    tools = [{"type": c.get("web_search_tool", "web_search_20260209"), "name": "web_search",
              "max_uses": c.get("max_searches", 15)}] if web_search else []
    content = [{"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}}
               for mt, b64 in _img_parts(images)] + [{"type": "text", "text": prompt}]
    messages = [{"role": "user", "content": content if images else prompt}]
    resp = None
    u = {"in": 0, "out": 0, "cr": 0, "cw": 0}
    for _ in range(8):  # long searches can pause; let Claude continue
        kw = dict(model=agent_setting("claude")[0], max_tokens=max_tokens, system=system, messages=messages)
        if tools:
            kw["tools"] = tools
        resp = _claude.messages.create(**kw)
        us = getattr(resp, "usage", None)
        if us is not None:
            u["in"] += getattr(us, "input_tokens", 0) or 0
            u["out"] += getattr(us, "output_tokens", 0) or 0
            u["cr"] += getattr(us, "cache_read_input_tokens", 0) or 0
            u["cw"] += getattr(us, "cache_creation_input_tokens", 0) or 0
        if resp.stop_reason != "pause_turn":
            break
        messages = messages + [{"role": "assistant", "content": resp.content}]
    n = sum(1 for b in resp.content if getattr(b, "type", "") == "server_tool_use")
    if n:
        log(f"Claude ran {n} web searches")
    _record("claude", u["in"], u["out"], u["cr"], u["cw"], n)
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


# ── Claude Code with your Claude subscription (no API fees) ────
def _img_parts(images):
    """(media_type, base64) for each image file, at most 20, skipping unreadable ones."""
    import base64
    out = []
    for f in (images or [])[:20]:
        try:
            data = Path(f).read_bytes()
        except OSError:
            continue
        mt = "image/png" if str(f).lower().endswith(".png") else "image/webp" if str(f).lower().endswith(".webp") else "image/jpeg"
        out.append((mt, base64.b64encode(data).decode()))
    return out


AGENT_OF_STEP = {"research": "research", "strategy": "strategy", "writing": "writer", "rewrite": "writer",
                 "review": "reviewer", "references": "casting", "models": "model_finder",
                 "director": "director", "director-fix": "director", "director-review": "art_reviewer",
                 "qa": "quality_check", "factcheck": "reviewer", "director-verify": "art_reviewer",
                 "topic-contest": "reviewer"}


def agent_setting(section: str = "claude_code") -> tuple[str, str]:
    """(model, effort) for the agent running the current step, from ai.<section>.agents in config.yaml."""
    c = AI.get(section, {})
    a = (c.get("agents") or {}).get(AGENT_OF_STEP.get(_STEP, ""), {}) or {}
    model = a.get("model") or c.get("model") or AI.get("claude", {}).get("model", "claude-sonnet-5-5")
    effort = str(a.get("effort") or c.get("effort") or "").strip().lower()
    return model, effort if effort in ("low", "medium", "high", "xhigh", "max") else ""


_EFFORT_OK = {"ok": True}      # turned off if this Claude Code version doesn't know --effort


def _ask_claude_code(system: str, prompt: str, web_search: bool, images=None) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise AIError("Claude Code isn't installed (npm install -g @anthropic-ai/claude-code)")
    c = AI.get("claude_code", {})
    tools = ",".join(t for t in (["WebSearch", "WebFetch"] if web_search else []) + (["Read"] if images else []))
    cmd = [exe, "-p", "Do the task given on standard input. Reply only in the format it asks for.",
           "--output-format", "json", "--system-prompt", system,
           "--model", agent_setting()[0],
           "--tools", tools, "--permission-mode", "dontAsk", "--permission-prompts", "none",
           "--max-turns", str(c.get("max_turns", 40))]
    if tools:
        cmd += ["--allowedTools", tools]
    effort = agent_setting()[1]
    if effort and _EFFORT_OK["ok"]:
        cmd += ["--effort", effort]
    # An API key would take priority over your subscription token, so hide it from Claude Code
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    with tempfile.TemporaryDirectory() as empty_dir:  # no project files/settings for Claude Code to load
        if images:   # copy the pictures next to Claude Code so it can open them with its Read tool
            names = []
            for i, f in enumerate(images[:20]):
                dst = Path(empty_dir) / f"img_{i:02d}_{Path(f).name}"
                try:
                    shutil.copy(f, dst)
                    names.append(dst.name)
                except OSError:
                    pass
            if names:
                prompt = (prompt + "\n\nIMAGES: open and look at EVERY one of these files with the Read tool before "
                          "answering (they are in your current folder):\n" + "\n".join(names))
        res = subprocess.run(cmd, input=prompt, capture_output=True, text=True, env=env,
                             cwd=empty_dir, timeout=1800)
        if res.returncode != 0 and "--effort" in cmd and "effort" in (res.stderr or "").lower():
            _EFFORT_OK["ok"] = False           # older Claude Code: run without the effort setting
            log("This Claude Code doesn't support --effort; using its default effort")
            i = cmd.index("--effort")
            cmd = cmd[:i] + cmd[i + 2:]
            res = subprocess.run(cmd, input=prompt, capture_output=True, text=True, env=env,
                                 cwd=empty_dir, timeout=1800)
    try:
        data = json.loads(res.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        raise AIError(f"Claude Code failed: {(res.stderr or res.stdout)[-600:]}")
    if data.get("is_error") or res.returncode != 0:
        raise AIError(f"Claude Code error ({data.get('api_error') or data.get('terminal_reason')}): "
                      f"{str(data.get('result'))[:400]}")
    us = data.get("usage") or {}
    n = (us.get("server_tool_use") or {}).get("web_search_requests", 0)
    if n:
        log(f"Claude (your plan) ran {n} web searches")
    _record("claude_code", us.get("input_tokens"), us.get("output_tokens"), us.get("cache_read_input_tokens"),
            us.get("cache_creation_input_tokens"), n, data.get("total_cost_usd"))
    return data.get("result") or ""


# ── Gemini (free tier) ─────────────────────────────────────────
def _gemini_call(model: str, system: str, prompt: str, search: bool, max_tokens: int, images=None) -> str:
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": mt, "data": b64}}
                                                for mt, b64 in _img_parts(images)] + [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.8},
    }
    if search:
        body["tools"] = [{"google_search": {}}]
    r = requests.post(GEMINI_URL.format(model=model), json=body, timeout=300,
                      headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    if r.status_code >= 400:
        raise AIError(f"{r.status_code} {model}: {r.text[:300]}")
    data = r.json()
    cands = data.get("candidates") or []
    if not cands:
        raise AIError(f"{model}: empty answer ({str(data.get('promptFeedback'))[:200]})")
    text = "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", []))
    gm = cands[0].get("groundingMetadata") or {}
    if gm.get("webSearchQueries"):
        log(f"Gemini searched Google {len(gm['webSearchQueries'])}x")
    um = data.get("usageMetadata") or {}
    _record("gemini", um.get("promptTokenCount"), (um.get("candidatesTokenCount") or 0) + (um.get("thoughtsTokenCount") or 0),
            um.get("cachedContentTokenCount"), 0, len(gm.get("webSearchQueries") or []))
    if not text.strip():
        raise AIError(f"{model}: blank text (finishReason={cands[0].get('finishReason')})")
    return text


def _ask_gemini(system: str, prompt: str, web_search: bool, max_tokens: int, images=None) -> str:
    g = AI.get("gemini", {})
    models = g.get("search_models" if web_search else "models") or ["gemini-2.5-flash", "gemini-2.5-flash-lite"]
    attempts = [(m, web_search) for m in models]
    if web_search:  # if free search grounding is unavailable, still answer (from the free trend feed)
        attempts += [(m, False) for m in (g.get("models") or models)]
    last = None
    for model, search in attempts:
        for wait in (0, 40):  # one patient retry per model for per-minute limits
            if wait:
                time.sleep(wait)
            try:
                return _gemini_call(model, system, prompt, search, max_tokens, images)
            except AIError as e:
                last = e
                msg = str(e)
                log(f"Gemini {model}{' +search' if search else ''} failed: {msg[:160]}")
                per_minute = "429" in msg and "PerDay" not in msg and "per day" not in msg.lower()
                if not per_minute:
                    break  # daily limit / unsupported → move on to the next option
            except requests.RequestException as e:
                last = e
                break
    raise AIError(f"All free Gemini options failed. Last error: {last}")


# ── public API (used by every agent role) ──────────────────────
def ask(system: str, prompt: str, *, web_search: bool = False, max_tokens: int = 8000, images=None) -> str:
    """images = optional list of picture files the AI should look at (references, test renders)."""
    p = provider()
    if p == "claude_code":
        try:
            return _ask_claude_code(system, prompt, web_search, images)
        except AIError as e:
            if AI.get("claude_code", {}).get("fallback_to_gemini", True) and os.environ.get("GEMINI_API_KEY"):
                log(f"{str(e)[:200]} → falling back to free Gemini for this step")
                return _ask_gemini(system, prompt, web_search, max(max_tokens, 8192), images)
            raise
    if p == "claude":
        return _ask_claude(system, prompt, web_search, max_tokens, images)
    return _ask_gemini(system, prompt, web_search, max(max_tokens, 8192), images)


def _extract_json(text: str):
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    raw = m.group(1) if m else text[text.find("{"): text.rfind("}") + 1]
    return json.loads(raw)


def ask_json(system: str, prompt: str, **kw) -> dict:
    """Ask for a JSON object; repairs the answer once if it isn't valid JSON."""
    prompt += "\n\nReply with ONLY one JSON object inside a ```json code block. No other text."
    text = ask(system, prompt, **kw)
    try:
        return _extract_json(text)
    except (json.JSONDecodeError, ValueError):
        log("Fixing invalid JSON…")
        fixed = ask("You repair broken JSON. Output only valid JSON.", f"Make this valid JSON, keeping all content:\n\n{text}")
        return _extract_json(fixed)

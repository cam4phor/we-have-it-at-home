"""Summarize Claude Code session logs: skills used, corrections, keyword moments.

Streams each session file one line at a time and skips lines that cannot matter
before parsing JSON, so 100+ MB logs stay cheap. Read-only.
"""
import json
import re
from datetime import date
from pathlib import Path

from .scrub import scrub, snippet

_USER_MARKS = (b'"type":"user"', b'"type": "user"')
_ASSISTANT_MARKS = (b'"type":"assistant"', b'"type": "assistant"')
_CORRECTION = re.compile(
    r"^(?:no|nope|wrong|that's wrong|thats wrong|redo|undo|revert|stop|not what|"
    r"why did you|don't|dont)\b")
_INTERRUPT = "[Request interrupted by user"
_SKIP_PREFIXES = ("<", "This session is being continued", "Caveat:")
_WINDOW = 300
_PER_SESSION_FIRST = 3


def _has(line, marks):
    return any(m in line for m in marks)


def _prompt_text(rec):
    """Text of a real user prompt, or None for tool results, wrappers, meta."""
    if rec.get("isMeta") or rec.get("isSidechain"):
        return None
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        text = "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and b.get("type") == "text"
                         and isinstance(b.get("text"), str))
    else:
        return None
    return text if text.strip() else None


def _read_session(path):
    """Return dict of facts for one session file."""
    out = {"stamps": [], "cwds": set(), "events": [], "tool_calls": []}
    seen_ids = set()
    try:
        f = open(path, "rb")
    except OSError:
        return out
    with f:
        for raw in f:
            is_user = _has(raw, _USER_MARKS)
            is_assistant = not is_user and _has(raw, _ASSISTANT_MARKS)
            if not (is_user or is_assistant):
                continue
            if is_user and b'"tool_result"' in raw:
                continue
            if is_assistant and b'"tool_use"' not in raw:
                continue
            try:
                rec = json.loads(raw.decode("utf-8", "ignore"))
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            ts = rec.get("timestamp")
            if isinstance(ts, str) and len(ts) >= 10:
                out["stamps"].append(ts)
            if is_user and not rec.get("isSidechain") and isinstance(rec.get("cwd"), str):
                out["cwds"].add(rec["cwd"])
            if is_user:
                if rec.get("type") != "user":
                    continue
                text = _prompt_text(rec)
                if text is not None:
                    out["events"].append(("prompt", text, ts))
            else:
                if rec.get("type") != "assistant" or rec.get("isSidechain"):
                    continue
                content = (rec.get("message") or {}).get("content")
                if not isinstance(content, list):
                    continue
                for b in content:
                    if not isinstance(b, dict) or b.get("type") != "tool_use":
                        continue
                    tid = b.get("id")
                    if tid in seen_ids:
                        continue
                    seen_ids.add(tid)
                    name = b.get("name")
                    out["tool_calls"].append(name)
                    if name == "Skill":
                        skill = (b.get("input") or {}).get("skill")
                        if isinstance(skill, str) and skill:
                            out["events"].append(("skill", skill, ts))
    return out


def _is_correction(text):
    if any(ln.lstrip().startswith(_INTERRUPT) for ln in text.split("\n")):
        return True
    return bool(_CORRECTION.match(text.strip().lower()))


def _keyword_snippet(text, keywords):
    low = text.lower()
    hits = [(low.find(k), k) for k in keywords]
    hits = [h for h in hits if h[0] >= 0]
    if not hits:
        return None
    i, kw = min(hits)
    window = scrub(text[max(0, i - _WINDOW):i + _WINDOW])
    # Scrubbing shortens text, so locate the keyword again in the scrubbed window.
    j = window.lower().find(kw)
    return snippet(window, around=max(j, 0))


def summarize(projects_dir, keywords, installed_names, now):
    projects_dir = Path(projects_dir)
    keywords = [k.lower() for k in keywords if k]
    sessions = 0
    stamps = []
    projects = set()
    fired = {}
    tool_counts = {}
    corr_total = 0
    near = {}
    matched = []  # (ts, snippet)
    session_prompts = []  # (first_ts, [snippets])

    files = []
    if projects_dir.is_dir():
        for proj in sorted(projects_dir.iterdir()):
            if proj.is_dir():
                files.extend(sorted(p for p in proj.glob("*.jsonl") if p.is_file()))

    for path in files:
        sessions += 1
        facts = _read_session(path)
        stamps.extend(facts["stamps"])
        for c in facts["cwds"]:
            base = c.rstrip("/").rsplit("/", 1)[-1]
            if base:
                projects.add(base)
        for name in facts["tool_calls"]:
            if isinstance(name, str):
                tool_counts[name] = tool_counts.get(name, 0) + 1
        last_skill, remaining = None, 0
        firsts = []
        for kind, value, ts in facts["events"]:
            if kind == "skill":
                d = fired.setdefault(value, {"count": 0, "sess": set(), "last": ""})
                d["count"] += 1
                d["sess"].add(str(path))
                if isinstance(ts, str) and ts[:10] > d["last"]:
                    d["last"] = ts[:10]
                last_skill, remaining = value, 3
                continue
            text = value
            if text.startswith(_SKIP_PREFIXES):
                continue  # wrappers are not prompts: no correction, no window use
            correction = _is_correction(text)
            if correction:
                corr_total += 1
            if remaining > 0 and last_skill:
                remaining -= 1
                if correction:
                    near[last_skill] = near.get(last_skill, 0) + 1
            if text.lstrip().startswith(_INTERRUPT):
                continue
            if len(firsts) < _PER_SESSION_FIRST:
                firsts.append(snippet(text))
            if keywords:
                sn = _keyword_snippet(text, keywords)
                if sn is not None:
                    matched.append((ts or "", sn))
        if firsts:
            session_prompts.append((min(facts["stamps"], default=""), firsts))

    dates = sorted(s[:10] for s in stamps)
    first = dates[0] if dates else None
    last = dates[-1] if dates else None
    days = 0
    if first:
        try:
            days = (date.fromisoformat(last) - date.fromisoformat(first)).days + 1
        except ValueError:
            days = 0

    skills_fired = sorted(
        ({"name": n, "count": d["count"], "sessions": len(d["sess"]), "last": d["last"]}
         for n, d in fired.items()),
        key=lambda x: (-x["count"], x["name"]))
    keys = set()
    for n in fired:
        keys.add(n)
        keys.add(n.rsplit(":", 1)[-1])
    never = [n for n in installed_names
             if n not in keys and n.rsplit(":", 1)[-1] not in keys]

    session_prompts.sort(key=lambda x: x[0], reverse=True)
    first_prompts = [p for _, ps in session_prompts for p in ps][:60]
    matched.sort(key=lambda x: x[0], reverse=True)

    return {
        "sessions": sessions,
        "first": first,
        "last": last,
        "days": days,
        "projects": sorted(projects),
        "skills_fired": skills_fired,
        "never_fired": never,
        "tool_mix": [[n, c] for n, c in
                     sorted(tool_counts.items(), key=lambda x: (-x[1], x[0]))[:10]],
        "corrections": {"total": corr_total, "near_skill": near},
        "matched_moments": len(matched),
        "snippets": [s for _, s in matched[:40]],
        "first_prompts": first_prompts,
        "enough_history": sessions >= 10 and days >= 7,
    }

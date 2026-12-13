"""Summarize Claude Code session logs: skills used, corrections, keyword moments.

Streams each session file one line at a time (lines over 8 MB, which are tool results,
are skipped without being held whole) and skips lines that cannot matter before parsing
JSON, so 100+ MB logs stay cheap. Read-only.
"""
import json
import re
from datetime import date, datetime
from pathlib import Path

from .scrub import scrub, snippet, window

_USER_MARKS = (b'"type":"user"', b'"type": "user"')
_ASSISTANT_MARKS = (b'"type":"assistant"', b'"type": "assistant"')
_CORRECTION = re.compile(
    r"^(?:no|nope|wrong|that's wrong|thats wrong|redo|undo|revert|stop|not what|"
    r"why did you|don't|dont)\b")
_INTERRUPT = "[Request interrupted by user"
_COMMAND_NAME = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")
# Text Claude Code wraps around or puts in place of a prompt, or marks as written by others
# (<artifact-content-authored-by-others/>). Pasted content (<pasted_content ...>) and other markup
# a user types are real prompts.
_SKIP_PREFIXES = ("<command-", "<local-command-", "<system-reminder", "<bash-", "<task-notification",
                  "<user-prompt-submit-hook", "<artifact-content-authored-by-others",
                  "This session is being continued", "Caveat:")
_WINDOW = 1500  # raw text kept each side of a keyword before scrubbing
_MAX_LINE = 8 * 1024 * 1024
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


def _lines(f):
    """Lines of a binary file; a line over _MAX_LINE is skipped without reading it whole."""
    while True:
        raw = f.readline(_MAX_LINE)
        if not raw:
            return
        if len(raw) >= _MAX_LINE and not raw.endswith(b"\n"):
            while True:  # over-long: read past the rest of it in bounded pieces
                rest = f.readline(_MAX_LINE)
                if not rest or rest.endswith(b"\n"):
                    break
            continue
        yield raw


def _read_session(path):
    """Return dict of facts for one session file."""
    out = {"stamps": [], "cwds": set(), "events": [], "tool_calls": []}
    seen_ids = set()
    seen_prompts = set()
    try:
        f = open(path, "rb")
    except OSError:
        return out
    with f:
        for raw in _lines(f):
            # Cheap byte prefilter, a superset: the parsed "type" decides below.
            maybe_user = _has(raw, _USER_MARKS)
            maybe_assistant = _has(raw, _ASSISTANT_MARKS)
            if not (maybe_user or maybe_assistant):
                continue
            if not maybe_assistant and b'"tool_result"' in raw:
                continue
            if not maybe_user and b'"tool_use"' not in raw:
                continue
            try:
                rec = json.loads(raw.decode("utf-8", "ignore"))
            except ValueError:
                continue
            if not isinstance(rec, dict) or rec.get("type") not in ("user", "assistant"):
                continue
            is_user = rec["type"] == "user"
            ts = rec.get("timestamp")
            if isinstance(ts, str) and len(ts) >= 10:
                out["stamps"].append(ts)
            if is_user and not rec.get("isSidechain") and isinstance(rec.get("cwd"), str):
                out["cwds"].add(rec["cwd"])
            if is_user:
                text = _prompt_text(rec)
                if text is None:
                    continue
                if "parentUuid" in rec:  # the same prompt sent again on the same turn: once
                    key = (rec.get("parentUuid"), text)
                    if key in seen_prompts:
                        continue
                    seen_prompts.add(key)
                out["events"].append(("prompt", text, ts))
            else:
                if rec.get("isSidechain"):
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
                    elif name in ("Agent", "Task"):
                        sub = (b.get("input") or {}).get("subagent_type")
                        if isinstance(sub, str) and ":" in sub:
                            out["events"].append(("agent", sub, ts))
    return out


def _is_correction(text):
    if any(ln.lstrip().startswith(_INTERRUPT) for ln in text.split("\n")):
        return True
    return bool(_CORRECTION.match(text.strip().lower()))


def _keyword_re(keywords):
    """Keywords matched at the start of a word, any case ("plan" matches "Planning", not "unplanned")."""
    if not keywords:
        return None
    alts = "|".join(re.escape(k) for k in sorted(keywords, key=len, reverse=True))
    return re.compile(r"(?<!\w)(?:" + alts + ")", re.I)


def _keyword_snippet(text, kw_re):
    m = kw_re.search(text)
    if not m:
        return None
    i = m.start()
    raw, _ = window(text, i - _WINDOW, i + _WINDOW)
    scrubbed = scrub(raw)
    # Scrubbing shortens text, so locate the keyword again in the scrubbed window.
    m2 = kw_re.search(scrubbed)
    return snippet(scrubbed, around=m2.start() if m2 else 0)


def _slash_names(installed_names):
    """Map what a user can type after / to the installed name: full name, or the part after ':'."""
    out = {}
    for n in installed_names:
        out.setdefault(n.rsplit(":", 1)[-1], n)
    for n in installed_names:
        out[n] = n
    return out


def _slash_skill(text, slash_names):
    if not text.lstrip().startswith("<"):
        return None
    m = _COMMAND_NAME.search(text)
    return slash_names.get(m.group(1)) if m else None


def _has_real_turn(events, slash_names):
    """True if the user typed a prompt (not only wrappers) or a skill or agent ran."""
    for kind, value, _ in events:
        if kind != "prompt":
            return True
        if _slash_skill(value, slash_names) or not value.lstrip().startswith(_SKIP_PREFIXES):
            return True
    return False


def summarize(projects_dir, keywords, installed_names, now):
    """`now` (a datetime or date) ends the history span: `days` runs from the first log to now."""
    projects_dir = Path(projects_dir)
    keywords = list(dict.fromkeys(k.strip().lower() for k in keywords if k and k.strip()))
    kw_re = _keyword_re(keywords)
    slash_names = _slash_names([n for n in installed_names if isinstance(n, str) and n])
    matched_sess = set()
    sessions = 0
    stamps = []
    projects = set()
    fired = {}
    agents = {}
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
        facts = _read_session(path)
        if not _has_real_turn(facts["events"], slash_names):
            continue  # a stub log (opened, resumed or bridged, nothing typed) is not a session
        sessions += 1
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
            if kind == "agent":
                d = agents.setdefault(value, {"count": 0, "sess": set(), "last": ""})
                d["count"] += 1
                d["sess"].add(str(path))
                if isinstance(ts, str) and ts[:10] > d["last"]:
                    d["last"] = ts[:10]
                continue
            slash = None if kind == "skill" else _slash_skill(value, slash_names)
            if kind == "skill" or slash:
                name = slash or value
                d = fired.setdefault(name, {"count": 0, "sess": set(), "last": "", "slash": 0})
                d["count"] += 1
                d["slash"] += 1 if slash else 0
                d["sess"].add(str(path))
                if isinstance(ts, str) and ts[:10] > d["last"]:
                    d["last"] = ts[:10]
                last_skill, remaining = name, 3
                continue
            text = value
            if text.lstrip().startswith(_SKIP_PREFIXES):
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
            if kw_re:
                sn = _keyword_snippet(text, kw_re)
                if sn is not None:
                    matched.append((ts or "", sn))
                    matched_sess.add(str(path))
        if firsts:
            session_prompts.append((min(facts["stamps"], default=""), firsts))

    dates = sorted(s[:10] for s in stamps)
    first = dates[0] if dates else None
    last = dates[-1] if dates else None
    days = 0
    if first:
        today = now.date() if isinstance(now, datetime) else now
        try:
            end = date.fromisoformat(last)
            if isinstance(today, date) and today > end:
                end = today
            days = (end - date.fromisoformat(first)).days + 1
        except ValueError:
            days = 0

    skills_fired = sorted(
        ({"name": n, "count": d["count"], "sessions": len(d["sess"]), "last": d["last"],
          "slash": d["slash"]}
         for n, d in fired.items()),
        key=lambda x: (-x["count"], x["name"]))
    agents_used = {n: {"count": d["count"], "sessions": len(d["sess"]), "last": d["last"]}
                   for n, d in sorted(agents.items())}
    plug = {}
    for via, src in (("skills", fired), ("agents", agents)):
        for n, d in src.items():
            if ":" not in n:
                continue
            e = plug.setdefault(n.split(":", 1)[0], {"sess": set(), "last": "", "via": []})
            e["sess"] |= d["sess"]
            e["last"] = max(e["last"], d["last"])
            if via not in e["via"]:
                e["via"].append(via)
    plugins_used = {n: {"sessions": len(e["sess"]), "last": e["last"], "via": e["via"]}
                    for n, e in sorted(plug.items())}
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
        "agents_used": agents_used,
        "plugins_used": plugins_used,
        "tool_mix": [[n, c] for n, c in
                     sorted(tool_counts.items(), key=lambda x: (-x[1], x[0]))[:10]],
        "corrections": {"total": corr_total, "near_skill": near},
        "keywords": keywords,
        "matched_moments": len(matched),
        "matched_sessions": len(matched_sess),
        "snippets": [s for _, s in matched[:40]],
        "first_prompts": first_prompts,
        "enough_history": sessions >= 10 and days >= 7,
    }


_BRIEF_SNIPPETS = 25
_BRIEF_SNIPPET_CHARS = 160
_BRIEF_PROMPTS = 24
_BRIEF_PROMPT_CHARS = 120


def _cut(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "\u2026"


def brief(h: dict) -> dict:
    """Compact view of a summarize() result for the model to read.

    Same numbers; one line per skill, agent and plugin; project names left out (only their
    count); the newest 25 snippets and 24 first prompts, each cut short. The full result is
    what goes into report.json."""
    def used(n, d):
        line = f"{n}: {d.get('count', 0)} times in {d.get('sessions', 0)} sessions, last {d.get('last') or '?'}"
        return line + (f", {d['slash']} typed" if d.get("slash") else "")

    return {
        "sessions": h.get("sessions"),
        "first": h.get("first"),
        "last": h.get("last"),
        "days": h.get("days"),
        "enough_history": h.get("enough_history"),
        "projects": len(h.get("projects") or []),
        "skills_fired": [used(s.get("name"), s) for s in h.get("skills_fired") or []],
        "never_fired": h.get("never_fired") or [],
        "agents_used": [used(n, d) for n, d in (h.get("agents_used") or {}).items()],
        "plugins_used": [f"{n}: {d.get('sessions', 0)} sessions, last {d.get('last') or '?'}, via "
                         + "+".join(d.get("via") or [])
                         for n, d in (h.get("plugins_used") or {}).items()],
        "tool_mix": h.get("tool_mix") or [],
        "corrections": h.get("corrections") or {},
        "keywords": h.get("keywords") or [],
        "matched_moments": h.get("matched_moments"),
        "matched_sessions": h.get("matched_sessions"),
        "snippets": [_cut(x, _BRIEF_SNIPPET_CHARS) for x in (h.get("snippets") or [])[:_BRIEF_SNIPPETS]],
        "first_prompts": [_cut(x, _BRIEF_PROMPT_CHARS)
                          for x in (h.get("first_prompts") or [])[:_BRIEF_PROMPTS]],
    }

"""List the skills and commands the user already has installed (read-only)."""
from __future__ import annotations

import json
import math
from pathlib import Path


_FM_MAX_LINES = 60
_FM_MAX_LINE = 1 << 20


def read_frontmatter(path: Path) -> dict:
    """Parse `key: value` lines between `---` fences; indented lines fold into the previous key.

    No closing fence within the first 60 lines means no frontmatter.
    """
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            first = f.readline(16)  # "---" and a line end; a long first line is no fence
            if first.strip() != "---":
                return {}
            lines = [first] + [f.readline(_FM_MAX_LINE) for _ in range(_FM_MAX_LINES)]
    except OSError:
        return {}
    return parse_frontmatter(lines)


def frontmatter_from_text(text: str) -> dict:
    """read_frontmatter for text already in memory: same rules, same 60-line limit."""
    lines = text.splitlines(keepends=True)[:_FM_MAX_LINES + 1]
    if lines:
        lines[0] = lines[0].lstrip("\ufeff")
    return parse_frontmatter(lines)


def parse_frontmatter(lines: list) -> dict:
    lines = [ln.rstrip("\r\n") for ln in lines if ln]
    if not lines or lines[0].strip() != "---":
        return {}
    end = next((i for i, ln in enumerate(lines[1:], 1) if ln.strip() == "---"), None)
    if end is None:
        return {}
    out: dict = {}
    key = None
    for line in lines[1:end]:
        if not line.strip():
            continue  # a blank line inside a folded or literal value keeps the value going
        if line[:1] in (" ", "\t") and key:
            out[key] = (out[key] + " " + line.strip()).strip()
        elif ":" in line:
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            if val in (">", "|", ">-", "|-"):
                val = ""
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            out[key] = val
        else:
            key = None
    return out


def _load_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _entry(name, kind, source, path):
    fm = read_frontmatter(path)
    desc = fm.get("description", "")
    return {
        "name": name,
        "kind": kind,
        "source": source,
        "description": desc,
        "path": str(path),
        "always_on_tokens": math.ceil((len(name) + len(desc)) / 4),
    }


def _skills_in(root: Path, prefix: str, source: str):
    for f in sorted(Path(root).glob("skills/*/SKILL.md")):
        yield _entry(prefix + f.parent.name, "skill", source, f)


def _commands_in(root: Path, prefix: str, source: str):
    for f in sorted(Path(root).glob("commands/*.md")):
        if f.is_file():
            yield _entry(prefix + f.stem, "command", source, f)


def _same_dir(a, b) -> bool:
    try:
        return Path(a).expanduser().resolve() == Path(b).expanduser().resolve()
    except (OSError, TypeError, ValueError):
        return False


def _pick_install(entries, scope: str, project_dir):
    """The installed_plugins entry for where the plugin was enabled, else the first."""
    if not isinstance(entries, list) or not entries:
        return None
    for e in entries:
        if not isinstance(e, dict) or e.get("scope") != scope:
            continue
        if scope == "user" or not e.get("projectPath") or (
                project_dir and _same_dir(e["projectPath"], project_dir)):
            return e
    return entries[0] if isinstance(entries[0], dict) else None


def installed_skills(claude_home: Path, project_dir: Path | None) -> list:
    claude_home = Path(claude_home)
    out = list(_skills_in(claude_home, "", "user"))
    out += list(_commands_in(claude_home, "", "user"))
    settings = [("user", claude_home / "settings.json")]
    if project_dir and not _same_dir(Path(project_dir) / ".claude", claude_home):
        proj = Path(project_dir) / ".claude"
        out += list(_skills_in(proj, "", "project"))
        out += list(_commands_in(proj, "", "project"))
        # Later files win, as in Claude Code: user, then project, then local.
        settings += [("project", proj / "settings.json"), ("local", proj / "settings.local.json")]
    enabled = {}
    for scope, f in settings:
        e = _load_json(f).get("enabledPlugins")
        if isinstance(e, dict):
            for key, on in e.items():
                enabled[key] = scope if on else None
    plugins = _load_json(claude_home / "plugins" / "installed_plugins.json").get("plugins")
    if not isinstance(plugins, dict):
        return out
    for key, scope in enabled.items():
        if not scope or key not in plugins:
            continue
        entry = _pick_install(plugins[key], scope, project_dir)
        try:
            root = Path(entry["installPath"])
        except (KeyError, TypeError):
            continue
        plugin = key.split("@", 1)[0]
        out += list(_skills_in(root, plugin + ":", "plugin:" + plugin))
        out += list(_commands_in(root, plugin + ":", "plugin:" + plugin))
    return out


_BRIEF_DESC = 400
_BRIEF_MIN = 120
_BRIEF_BUDGET = 26000  # keeps the printed view under Claude Code's 30,000-character Bash output cap


def brief(entries: list) -> dict:
    """Compact view for the model: names and descriptions grouped by source, no paths.

    Descriptions are cut at 400 characters (the start says what a skill is for), and shorter
    when there are so many skills that the view would not fit in one command's output."""
    cap = max(_BRIEF_MIN, min(_BRIEF_DESC, _BRIEF_BUDGET // max(1, len(entries)) - 30))
    groups: dict = {}
    for e in entries:
        d = " ".join(str(e.get("description", "")).split())
        if len(d) > cap:
            d = d[:cap - 1].rstrip() + "…"
        label = e.get("name", "") + (" (command)" if e.get("kind") == "command" else "")
        groups.setdefault(e.get("source", ""), []).append(f"{label}: {d}" if d else label)
    return {"count": len(entries), "by_source": groups}

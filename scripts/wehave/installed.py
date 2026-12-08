"""List the skills and commands the user already has installed (read-only)."""
from __future__ import annotations

import json
import math
from pathlib import Path


_FM_MAX_LINES = 60


def read_frontmatter(path: Path) -> dict:
    """Parse `key: value` lines between `---` fences; indented lines fold into the previous key.

    No closing fence within the first 60 lines means no frontmatter.
    """
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            lines = [f.readline() for _ in range(_FM_MAX_LINES + 1)]
    except OSError:
        return {}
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


def installed_skills(claude_home: Path, project_dir: Path | None) -> list:
    claude_home = Path(claude_home)
    out = list(_skills_in(claude_home, "", "user"))
    if project_dir:
        out += list(_skills_in(Path(project_dir) / ".claude", "", "project"))
    enabled = _load_json(claude_home / "settings.json").get("enabledPlugins")
    plugins = _load_json(claude_home / "plugins" / "installed_plugins.json").get("plugins")
    if isinstance(enabled, dict) and isinstance(plugins, dict):
        for key, on in enabled.items():
            if not on or key not in plugins:
                continue
            try:
                root = Path(plugins[key][0]["installPath"])
            except (IndexError, KeyError, TypeError):
                continue
            plugin = key.split("@", 1)[0]
            out += list(_skills_in(root, plugin + ":", "plugin:" + plugin))
            for f in sorted(root.glob("commands/*.md")):
                out.append(_entry(plugin + ":" + f.stem, "command", "plugin:" + plugin, f))
    return out

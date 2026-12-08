"""Fetch a candidate skill/plugin/repo and describe it. Nothing in it is ever executed or imported."""
import json
import math
import os
import re
import subprocess
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

from .installed import read_frontmatter

_ERR = "Paste a GitHub link or a local folder"
_SKIP_DIRS = {"node_modules", "__pycache__", "venv"}
# Maintainer-only folders: not what a user gets. Dot-folders (.github, .git, ...) are skipped too,
# except the two Claude Code reads from a repo it is pointed at.
_REPO_ONLY_DIRS = {"tests", "docs"}
_KEEP_DOT_DIRS = {".claude", ".claude-plugin"}
# Extras a user may add later: listed under `optional`, left out of the counts.
_OPTIONAL_DIRS = {"presets", "extensions", "examples", "variants", "samples", "contrib"}
_SCRIPT_EXT = {".sh", ".py", ".ps1", ".js", ".ts"}
_SCRIPT_DIRS = {"scripts", "bin", "hooks"}
# Per-shell copies of one script (scripts/bash/x.sh, scripts/powershell/x.ps1, scripts/python/x.py).
_SHELL_DIRS = {"bash", "sh", "zsh", "powershell", "pwsh", "ps", "python", "py", "node", "js"}
_EXT_PREF = {".sh": 0, ".py": 1, ".js": 2, ".ts": 3, ".ps1": 4}
_MAX_FILES = 30
_PLUGIN_JSON = ".claude-plugin/plugin.json"
_CMD_START = re.compile(
    r"^(?:uv|uvx|pip|pip3|pipx|npm|npx|brew|curl|/plugin|claude\s+plugin)(?:\s|$)", re.I)
_PLUGIN_CMD = re.compile(r"^(?:/plugin|claude\s+plugin)(?:\s|$)", re.I)
_MD_LINK = re.compile(r"!?\[[^\]]*\]\([^)]*\)")


def resolve_link(link: str) -> dict:
    link = (link or "").strip()
    if not link:
        raise ValueError(_ERR)
    if re.match(r"^(?:https?://)?(?:www\.)?github\.com/", link, re.I):
        # Copied browser links often carry ?tab=..., #readme or a trailing slash.
        link = re.split(r"[?#]", link, maxsplit=1)[0].rstrip("/")
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(.*))?$", link)
    if not m and re.match(r"^[\w.-]+/[\w.-]+$", link) and not Path(link).expanduser().exists():
        m = re.match(r"^([\w.-]+)/([\w.-]+?)(?:\.git)?()$", link)
    if m:
        owner, repo, rest = m.group(1), m.group(2), (m.group(3) or "").strip("/")
        ref, subpath = None, ""
        parts = [p for p in rest.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("tree", "blob"):
            ref = parts[1]
            sub = parts[2:]
            if parts[0] == "blob":
                sub = sub[:-1]  # a file link means that file's folder
            if ".." in sub or "." in sub:
                raise ValueError(_ERR)
            subpath = "/".join(sub)
        return {
            "kind": "github",
            "clone_url": f"https://github.com/{owner}/{repo}.git",
            "ref": ref,
            "subpath": subpath,
            "name": repo,
        }
    p = Path(link).expanduser()
    if p.is_dir():
        return {"kind": "local", "clone_url": None, "ref": None, "subpath": "",
                "name": p.resolve().name, "path": str(p)}
    raise ValueError(_ERR)


def fetch(resolved: dict, dest: Path) -> Path:
    if resolved["kind"] == "local":
        return Path(resolved["path"]).expanduser()
    cmd = ["git", "clone", "--depth", "1", "--no-recurse-submodules"]
    if resolved.get("ref"):
        cmd += ["--branch", resolved["ref"]]
    cmd += [resolved["clone_url"], str(dest)]
    try:
        subprocess.run(cmd, env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1", "GIT_TERMINAL_PROMPT": "0"},
                       timeout=120, check=True)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        raise ValueError(f"Couldn't download {resolved['clone_url']}: "
                         "check the link is public and the branch exists.") from None
    base = Path(dest).resolve()
    target = (base / resolved["subpath"]).resolve()
    if target != base and base not in target.parents:
        raise ValueError(_ERR)
    if not target.is_dir():
        raise ValueError(f"That folder isn't in the repo: {resolved['subpath']}")
    return target


def _walk(root: Path):
    """Yield (relative posix path, absolute Path) for regular files; never follows links."""
    for dirpath, dirnames, filenames in os.walk(root):
        in_skills = os.path.basename(dirpath) == "skills"  # skills/docs is a skill, not docs
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS
                             and (not d.startswith(".") or d in _KEEP_DOT_DIRS)
                             and (in_skills or d not in _REPO_ONLY_DIRS)
                             and not os.path.islink(os.path.join(dirpath, d)))
        for f in sorted(filenames):
            p = Path(dirpath) / f
            if p.is_symlink():
                continue
            yield p.relative_to(root).as_posix(), p


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _json(path: Path) -> dict:
    try:
        data = json.loads(_read(path))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _entry(name, rel, path):
    return {"name": name, "description": read_frontmatter(path).get("description", ""), "path": rel}


def _install_steps(root: Path, readme_text: str) -> list:
    steps = []
    pp = root / "pyproject.toml"
    if pp.is_file() and tomllib:
        try:
            data = tomllib.loads(_read(pp))
        except ValueError:
            data = {}
        scripts = (data.get("project") or {}).get("scripts") or {}
        for name, target in scripts.items():
            steps.append(f"pyproject script: {name} -> {target}")
    pj = root / "package.json"
    if pj.is_file():
        data = _json(pj)
        binv = data.get("bin")
        if isinstance(binv, str):
            steps.append(f"package.json bin: {binv}")
        elif isinstance(binv, dict):
            for name, target in binv.items():
                steps.append(f"package.json bin: {name} -> {target}")
        scr = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
        for key in ("postinstall", "install"):
            if key in scr:
                steps.append(f"package.json {key}: {scr[key]}")
    n = 0
    fenced = False
    for line in readme_text.splitlines():
        s = line.strip()
        if s.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced and s.startswith("$ "):
            s = s[2:].strip()
        if not s or s.startswith(("#", "|")) or not _MD_LINK.sub("", s).strip(" -*+.,;:"):
            continue  # headings, comments, table rows, link-only lines
        if not (fenced or _CMD_START.match(s)):
            continue  # prose that mentions installing is not a step
        if "install" not in s.lower() and not _PLUGIN_CMD.match(s):
            continue
        if s[:200] in steps:
            continue
        steps.append(s[:200])
        n += 1
        if n >= 10:
            break
    return steps


def _inside(root: Path, rel: str):
    """Relative posix path of `rel` under root if it is a regular file inside root, else None."""
    if not isinstance(rel, str) or not rel.strip():
        return None
    base = root.resolve()
    target = (base / rel.strip()).resolve()
    if base not in target.parents or not target.is_file():
        return None
    return target.relative_to(base).as_posix()


def _plugin_json(root: Path, hooks: list, mcp: list) -> bool:
    """Add hooks and MCP servers declared in .claude-plugin/plugin.json. True if the file exists."""
    pj = root / _PLUGIN_JSON
    if not pj.is_file() or pj.is_symlink() or (root / ".claude-plugin").is_symlink():
        return False
    data = _json(pj)

    def paths(v):
        if isinstance(v, str):
            return [v]
        return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []

    h = data.get("hooks")
    if isinstance(h, dict):
        if _PLUGIN_JSON not in hooks:
            hooks.append(_PLUGIN_JSON)
    for rel in paths(h):
        rel = _inside(root, rel)
        if rel and rel not in hooks:
            hooks.append(rel)
    m = data.get("mcpServers")
    servers = [m] if isinstance(m, dict) else []
    for rel in paths(m):
        rel = _inside(root, rel)
        if rel:
            d = _json(root / rel)
            servers.append(d.get("mcpServers") if isinstance(d.get("mcpServers"), dict) else d)
    for sv in servers:
        mcp.extend(k for k in sv if k not in mcp)
    return True


def _group_scripts(rels: list) -> dict:
    """One entry per script stem across shell copies: {primary path: [all variant paths]}."""
    groups = {}
    for rel in rels:
        parts = rel.split("/")
        folder = "/".join(p for p in parts[:-1] if p.lower() not in _SHELL_DIRS)
        stem = os.path.splitext(parts[-1])[0].lower().replace("_", "-")
        groups.setdefault((folder, stem), []).append(rel)
    out = {}
    for variants in groups.values():
        variants.sort()
        primary = min(variants, key=lambda r: (_EXT_PREF.get(os.path.splitext(r)[1].lower(), 9), r))
        out[primary] = variants
    return dict(sorted(out.items()))


def inventory(root: Path) -> dict:
    root = Path(root)
    skills, commands, hooks, scripts, mcp = [], [], [], [], []
    optional, optional_scripts = [], []
    readme = None
    for rel, p in _walk(root):
        parts = rel.split("/")
        name = parts[-1]
        is_optional = bool(_OPTIONAL_DIRS & set(parts[:-1]))
        if name == "SKILL.md":
            e = _entry(p.parent.name if len(parts) > 1 else root.name, rel, p)
            fm = read_frontmatter(p)
            if fm.get("name"):
                e["name"] = fm["name"]
            if is_optional:
                optional.append(dict(e, kind="skill"))
            else:
                skills.append(e)
        elif name.lower().endswith(".md") and "commands" in parts[:-1]:
            e = _entry(name[:-3], rel, p)
            if is_optional:
                optional.append(dict(e, kind="command"))
            else:
                commands.append(e)
        if name == "hooks.json":
            if is_optional:
                optional.append({"name": parts[-2] if len(parts) > 1 else name,
                                 "description": "", "path": rel, "kind": "hooks"})
            else:
                hooks.append(rel)
        if name == ".mcp.json" and not is_optional:
            servers = _json(p).get("mcpServers")
            if isinstance(servers, dict):
                mcp.extend(k for k in servers if k not in mcp)
        ext = os.path.splitext(name)[1].lower()
        if ext in _SCRIPT_EXT and (_SCRIPT_DIRS & set(parts[:-1])
                                   or name.lower().startswith(("install", "setup"))):
            (optional_scripts if is_optional else scripts).append(rel)
        if parts == [name] and name.lower().startswith("readme") and (
                readme is None or name.lower() == "readme.md"):
            readme = p
    has_plugin_json = _plugin_json(root, hooks, mcp)
    script_variants = _group_scripts(scripts)
    scripts = list(script_variants)
    for primary, variants in _group_scripts(optional_scripts).items():
        optional.append({"name": os.path.splitext(os.path.basename(primary))[0], "description": "",
                         "path": primary, "kind": "script", "variants": variants})
    optional.sort(key=lambda o: o["path"])
    readme_text = _read(readme) if readme else ""
    desc_chars = sum(len(e["name"]) + len(e["description"]) for e in skills + commands)
    sizes = {}
    tier = {}
    for rel in scripts:
        tier[rel] = 1 if os.path.basename(rel).lower().startswith(("install", "setup")) else 2
    for rel in hooks + [e["path"] for e in commands]:
        tier[rel] = 1
    for e in skills:
        tier[e["path"]] = 0
    if has_plugin_json:
        tier[_PLUGIN_JSON] = 0
    for rel in tier:
        try:
            sizes[rel] = (root / rel).stat().st_size
        except OSError:
            sizes[rel] = 0
    files = sorted(tier, key=lambda r: (tier[r], r.count("/"), sizes[r], r))[:_MAX_FILES]
    return {
        "name": root.name,
        "readme_head": "\n".join(readme_text.splitlines()[:60]),
        "skills": skills,
        "commands": commands,
        "hooks": hooks,
        "mcp_servers": mcp,
        "scripts": scripts,
        "script_variants": script_variants,
        "optional": optional,
        "install_steps": _install_steps(root, readme_text),
        "always_on_tokens": math.ceil(desc_chars / 4),
        "files_to_read": files,
    }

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
_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
_SCRIPT_EXT = {".sh", ".py", ".ps1", ".js", ".ts"}
_SCRIPT_DIRS = {"scripts", "bin", "hooks"}
_MAX_FILES = 30


def resolve_link(link: str) -> dict:
    link = (link or "").strip()
    if not link:
        raise ValueError(_ERR)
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
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS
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
    for line in readme_text.splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "install" in s.lower():
            steps.append(s[:200])
            n += 1
            if n >= 10:
                break
    return steps


def inventory(root: Path) -> dict:
    root = Path(root)
    skills, commands, hooks, scripts, mcp = [], [], [], [], []
    readme = None
    for rel, p in _walk(root):
        parts = rel.split("/")
        name = parts[-1]
        if name == "SKILL.md":
            skills.append(_entry(p.parent.name if len(parts) > 1 else root.name, rel, p))
            fm = read_frontmatter(p)
            if fm.get("name"):
                skills[-1]["name"] = fm["name"]
        elif name.lower().endswith(".md") and "commands" in parts[:-1]:
            commands.append(_entry(name[:-3], rel, p))
        if name == "hooks.json":
            hooks.append(rel)
        if name == ".mcp.json":
            servers = _json(p).get("mcpServers")
            if isinstance(servers, dict):
                mcp.extend(servers)
        ext = os.path.splitext(name)[1].lower()
        if ext in _SCRIPT_EXT and (_SCRIPT_DIRS & set(parts[:-1])
                                   or name.lower().startswith(("install", "setup"))):
            scripts.append(rel)
        if parts == [name] and name.lower().startswith("readme") and (
                readme is None or name.lower() == "readme.md"):
            readme = p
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
        "install_steps": _install_steps(root, readme_text),
        "always_on_tokens": math.ceil(desc_chars / 4),
        "files_to_read": files,
    }

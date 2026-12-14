"""Fetch a candidate skill/plugin/repo and describe it. Nothing in it is ever executed or imported."""
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

from .installed import read_frontmatter

_ERR = "Paste a GitHub link or a local folder"
_OUTSIDE = "That link points outside the repo"
_SHA = re.compile(r"[0-9a-fA-F]{40}")
_MAX_REF_PARTS = 3  # a ref like feature/foo/bar: tried 1, 2, then 3 segments long
_GIT_ENV = {"GIT_LFS_SKIP_SMUDGE": "1", "GIT_TERMINAL_PROMPT": "0"}
# Links come down as plain files, no hooks run, and no local-file remotes are followed.
_GIT_SAFE = ["-c", "core.symlinks=false", "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=never"]
_SKIP_DIRS = {"node_modules", "__pycache__", "venv"}
# Maintainer-only folders: not what a user gets. Dot-folders (.github, .git, ...) are skipped too,
# except the two Claude Code reads from a repo it is pointed at.
_REPO_ONLY_DIRS = {"tests", "docs"}
_KEEP_DOT_DIRS = {".claude", ".claude-plugin"}
# Extras a user may add later: listed under `optional`, left out of the counts.
_OPTIONAL_DIRS = {"presets", "extensions", "examples", "variants", "samples", "contrib"}
_SCRIPT_EXT = {".sh", ".py", ".ps1", ".js", ".ts"}
_SCRIPT_DIRS = {"scripts", "bin", "hooks"}
# Per-shell copies of one script live in sibling folders (scripts/bash/x.sh, scripts/powershell/x.ps1).
# A copy in a language folder (scripts/python/x.py) joins only when a shell copy exists.
_SHELL_DIRS = {"bash", "sh", "zsh", "powershell", "pwsh", "ps"}
_LANG_DIRS = {"python", "py", "node", "js"}
_EXT_PREF = {".sh": 0, ".py": 1, ".js": 2, ".ts": 3, ".ps1": 4}
_MAX_FILES = 30
_PLUGIN_JSON = ".claude-plugin/plugin.json"
_DESC_MAX = 1024  # Claude Code's own cap on a skill description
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
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(.*))?$", link, re.I)
    if not m and re.match(r"^[\w.-]+/[\w.-]+$", link) and not Path(link).expanduser().exists():
        m = re.match(r"^([\w.-]+)/([\w.-]+?)(?:\.git)?()$", link)
    if m:
        owner, repo, rest = m.group(1), m.group(2), (m.group(3) or "").strip("/")
        ref, subpath, alternates = None, "", []
        parts = [p for p in rest.split("/") if p]
        if len(parts) >= 2 and parts[0].lower() in ("tree", "blob"):
            if ".." in parts or "." in parts:
                raise ValueError(_OUTSIDE)
            blob = parts[0].lower() == "blob"
            after = parts[1:]
            if after[0].startswith("-"):
                raise ValueError(_ERR)  # never let a ref read as a git option
            if _SHA.fullmatch(after[0]):
                after[0] = after[0].lower()
            # A ref may hold slashes (feature/foo). Offline we can't tell, so fetch tries the
            # shortest first and these longer splits after it.
            splits = []
            for k in range(1, _MAX_REF_PARTS + 1):
                sub = after[k:]
                if blob:
                    if not sub:
                        break
                    sub = sub[:-1]  # a file link means that file's folder
                elif k > 1 and k > len(after):
                    break
                splits.append(["/".join(after[:k]), "/".join(sub)])
            (ref, subpath), alternates = splits[0], splits[1:]
        return {
            "kind": "github",
            "clone_url": f"https://github.com/{owner}/{repo}.git",
            "ref": ref,
            "subpath": subpath,
            "alternates": alternates,
            "name": repo,
        }
    p = Path(link).expanduser()
    if p.is_dir():
        return {"kind": "local", "clone_url": None, "ref": None, "subpath": "",
                "name": p.resolve().name, "path": str(p)}
    raise ValueError(_ERR)


def _git(cmd):
    subprocess.run(cmd[:1] + _GIT_SAFE + cmd[1:], env={**os.environ, **_GIT_ENV}, timeout=120, check=True)


def _download(url, ref, dest):
    """Shallow download of one ref (branch, tag or full commit SHA) into dest. Network: one clone or fetch."""
    if ref and _SHA.fullmatch(ref):
        # A commit can't be cloned with --branch: fetch just that commit, then check it out.
        Path(dest).mkdir(parents=True, exist_ok=True)
        _git(["git", "init", "-q", str(dest)])
        _git(["git", "-C", str(dest), "remote", "add", "origin", url])
        _git(["git", "-C", str(dest), "fetch", "-q", "--depth", "1", "--no-recurse-submodules",
              "origin", ref])
        _git(["git", "-C", str(dest), "-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD"])
        return
    cmd = ["git", "clone", "--depth", "1", "--no-recurse-submodules"]
    if ref:
        cmd += ["--branch", ref]
    _git(cmd + [url, str(dest)])


def fetch(resolved: dict, dest: Path) -> Path:
    if resolved["kind"] == "local":
        return Path(resolved["path"]).expanduser()
    dest = Path(dest)
    tries = [[resolved.get("ref"), resolved["subpath"]]] + list(resolved.get("alternates") or [])
    subpath = None
    for ref, sub in tries:
        existed = dest.exists()
        try:
            _download(resolved["clone_url"], ref, dest)
            subpath = sub
            break
        except FileNotFoundError:
            raise ValueError("git is not installed; install git and try again.") from None
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as e:
            if not existed and dest.exists() and not dest.is_symlink():
                shutil.rmtree(dest, ignore_errors=True)  # a half-made folder from this try
            if not isinstance(e, subprocess.CalledProcessError):
                break  # a timeout or OS error: a longer ref won't help
    if subpath is None:
        raise ValueError(f"Couldn't download {resolved['clone_url']}: "
                         "check the link is public and the branch exists.")
    base = dest.resolve()
    target = (base / subpath).resolve()
    if target != base and base not in target.parents:
        raise ValueError(_OUTSIDE)
    if not target.is_dir():
        raise ValueError(f"That folder isn't in the repo: {subpath}")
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
    desc = read_frontmatter(path).get("description", "")
    if len(desc) > _DESC_MAX:
        desc = desc[:_DESC_MAX] + " …"
    return {"name": name, "description": desc, "path": rel}


_TOML_KV = re.compile(r"""^\s*["']?([\w.-]+)["']?\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def _pyproject_scripts(text: str) -> dict:
    """[project.scripts] as {name: target}. Without tomllib (Python 3.10), a small line parse."""
    if tomllib:
        try:
            data = tomllib.loads(text)
        except ValueError:
            return {}
        scripts = (data.get("project") or {}).get("scripts")
        return scripts if isinstance(scripts, dict) else {}
    out, inside = {}, False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            inside = s.split("#", 1)[0].strip() == "[project.scripts]"
            continue
        m = _TOML_KV.match(line) if inside else None
        if m:
            out[m.group(1)] = m.group(2) if m.group(2) is not None else m.group(3)
    return out


def _manifest(root: Path, name: str):
    """root/name if it is a regular file, not a link (a link could point outside the repo)."""
    p = root / name
    return p if p.is_file() and not p.is_symlink() else None


def _install_steps(root: Path, readme_text: str) -> list:
    steps = []
    pp = _manifest(root, "pyproject.toml")
    if pp:
        for name, target in _pyproject_scripts(_read(pp)).items():
            steps.append(f"pyproject script: {name} -> {target}")
    pj = _manifest(root, "package.json")
    if pj:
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


def _inside_any(root: Path, rel: str):
    """(relative posix path, absolute Path) of `rel` if it is a file or folder inside root, else None."""
    if not isinstance(rel, str) or not rel.strip():
        return None
    base = root.resolve()
    target = (base / rel.strip()).resolve()
    if base not in target.parents or not (target.is_file() or target.is_dir()):
        return None
    return target.relative_to(base).as_posix(), target


def _servers(data) -> list:
    """Server names in an MCP config: its mcpServers map, or the file itself as that map."""
    if not isinstance(data, dict):
        return []
    if "mcpServers" in data:
        data = data["mcpServers"]
        return list(data) if isinstance(data, dict) else []
    return [k for k, v in data.items() if isinstance(v, dict)]


def _plugin_json(root: Path, hooks: list, mcp: list, skills: list, commands: list) -> bool:
    """Add hooks, MCP servers, and custom command/skill paths declared in .claude-plugin/plugin.json.

    True if the file exists."""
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
    names = _servers({"mcpServers": m}) if isinstance(m, dict) else []
    for rel in paths(m):
        rel = _inside(root, rel)
        if rel:
            try:
                names += _servers(json.loads(_read(root / rel)))
            except ValueError:
                pass
    mcp.extend(n for n in dict.fromkeys(names) if n not in mcp)

    have = {e["path"] for e in skills + commands}

    def files(rel):
        hit = _inside_any(root, rel)
        if not hit:
            return []
        rel, target = hit
        if target.is_file():
            return [(rel, target)]
        return [(f"{rel}/{r}", p) for r, p in _walk(target)]

    for spec in paths(data.get("commands")):
        for rel, p in files(spec):
            if rel.lower().endswith(".md") and rel not in have:
                have.add(rel)
                commands.append(_entry(p.stem, rel, p))
    for spec in paths(data.get("skills")):
        for rel, p in files(spec):
            if p.name == "SKILL.md" and rel not in have:
                have.add(rel)
                e = _entry(p.parent.name, rel, p)
                e["name"] = read_frontmatter(p).get("name") or e["name"]
                skills.append(e)
    return True


def _group_scripts(rels: list) -> dict:
    """One entry per script stem across shell copies: {primary path: [all variant paths]}.

    Copies are files with one stem in sibling shell folders under one parent (scripts/bash/x.sh,
    scripts/powershell/x.ps1); a sibling language folder's copy (scripts/python/x.py) joins
    only a group that has a shell copy. Same-stem files in one folder group too.
    """
    groups = {}
    for rel in rels:
        parts = rel.split("/")
        stem = os.path.splitext(parts[-1])[0].lower().replace("_", "-")
        parent = parts[-2].lower() if len(parts) > 1 else ""
        if parent in _SHELL_DIRS or parent in _LANG_DIRS:
            key = ("/".join(parts[:-2]), True, stem)
        else:
            key = ("/".join(parts[:-1]), False, stem)
        groups.setdefault(key, []).append(rel)
    final = []
    for (folder, sibling, stem), variants in groups.items():
        if sibling and not any(v.split("/")[-2].lower() in _SHELL_DIRS for v in variants):
            by_folder = {}
            for v in variants:  # no shell copy: each language folder stands alone
                by_folder.setdefault(v.rsplit("/", 1)[0], []).append(v)
            final.extend(by_folder.values())
        else:
            final.append(variants)
    out = {}
    for variants in final:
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
        if (name in ("settings.json", "settings.local.json") and len(parts) > 1
                and parts[-2] == ".claude" and not is_optional):
            h = _json(p).get("hooks")
            if isinstance(h, dict) and h:
                hooks.append(rel)
        ext = os.path.splitext(name)[1].lower()
        near_top = len(parts) <= 2  # install.sh, tools/setup.py; not src/pkg/installer.py
        if ext in _SCRIPT_EXT and (_SCRIPT_DIRS & set(parts[:-1]) or (
                near_top and name.lower().startswith(("install", "setup")))):
            (optional_scripts if is_optional else scripts).append(rel)
        if parts == [name] and name.lower().startswith("readme") and (
                readme is None or name.lower() == "readme.md"):
            readme = p
    has_plugin_json = _plugin_json(root, hooks, mcp, skills, commands)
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

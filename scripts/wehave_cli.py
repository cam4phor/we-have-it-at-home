"""Command line for we-have-it-at-home. Prints JSON only; errors as {"error": ...} with exit 2."""
import json
import sys

if sys.version_info < (3, 10):  # checked before anything newer is imported
    sys.stdout.write(json.dumps({"error": "Needs Python 3.10 or newer"}) + "\n")
    sys.exit(2)

import argparse
import shutil
from datetime import datetime, timezone
from pathlib import Path

# python3 -I leaves the script folder off sys.path, so add it explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from wehave import candidate, history, installed, page


class CliError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise CliError(message)


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _home():
    return Path.home() / ".claude"


def _default_run_dir():
    return _home() / "we-have-it-at-home" / datetime.now().strftime("%Y%m%d-%H%M%S")


_MARK = ".wehave-clone"  # written into every folder this tool clones; only those are ever deleted


def cmd_fetch(a):
    try:
        resolved = candidate.resolve_link(a.link)
        out = Path(a.out).expanduser() if a.out else _default_run_dir()
        dest = out / "candidate"
        root = None
        out.mkdir(parents=True, exist_ok=True)
        github = resolved["kind"] == "github"
        if github and (dest.exists() or dest.is_symlink()):
            if dest.is_symlink() or not (dest / _MARK).is_file():
                raise CliError(f"{dest} already exists and this tool didn't make it; "
                               "pick another --out folder.")
            shutil.rmtree(dest)
        try:
            root = candidate.fetch(resolved, dest)
        except ValueError:
            if github and dest.exists() and not dest.is_symlink():
                shutil.rmtree(dest, ignore_errors=True)  # only ever our own half-made clone
            raise
        if github:
            (dest / _MARK).write_text("Cloned by we-have-it-at-home; safe to delete.\n")
        inv = candidate.inventory(root)
        # The linked subfolder's or repo's name, not the "candidate" clone folder.
        if github and Path(root).resolve() != dest.resolve():
            inv["name"] = Path(root).resolve().name
        else:
            inv["name"] = resolved["name"]
        emit({"root": str(root), "run_dir": str(out), "inventory": inv})
    except ValueError as e:
        raise CliError(str(e))


def cmd_installed(a):
    project = Path(a.project).expanduser() if a.project else Path.cwd()
    emit({"installed": installed.installed_skills(_home(), project)})


def cmd_history(a):
    if a.installed_json:
        try:
            data = json.loads(Path(a.installed_json).expanduser().read_text())
            names = [s["name"] for s in data["installed"]]
        except (OSError, ValueError, KeyError, TypeError):
            raise CliError("Couldn't read the installed-skills file; run the installed step again.")
    else:
        names = [s["name"] for s in installed.installed_skills(_home(), Path.cwd())]
    projects = Path(a.projects).expanduser() if a.projects else _home() / "projects"
    keywords = [k.strip() for k in a.keywords.split(",") if k.strip()]
    emit(history.summarize(projects, keywords, names, datetime.now(timezone.utc)))


def cmd_page(a):
    try:
        report = json.loads(Path(a.report).expanduser().read_text())
    except (OSError, ValueError):
        raise CliError("Couldn't read the report file.")
    out = Path(a.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    emit({"page": str(page.render(report, out))})


def build():
    p = _Parser(prog="wehave_cli")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    f = sub.add_parser("fetch")
    f.add_argument("link")
    f.add_argument("--out")
    f.set_defaults(fn=cmd_fetch)
    i = sub.add_parser("installed")
    i.add_argument("--project")
    i.set_defaults(fn=cmd_installed)
    h = sub.add_parser("history")
    h.add_argument("--keywords", required=True)
    h.add_argument("--projects")
    h.add_argument("--installed-json")
    h.set_defaults(fn=cmd_history)
    g = sub.add_parser("page")
    g.add_argument("report")
    g.add_argument("--out", required=True)
    g.set_defaults(fn=cmd_page)
    return p


def main(argv=None):
    try:
        args = build().parse_args(argv)
        args.fn(args)
        return 0
    except CliError as e:
        emit({"error": str(e)})
        return 2
    except Exception as e:  # unexpected: JSON on stdout, detail on stderr
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit({"error": f"Unexpected problem: {type(e).__name__}"})
        return 2


if __name__ == "__main__":
    sys.exit(main())

"""Old-vs-new eval for the skill: same candidates, same answers, same model, two plugin dirs.

Runs `claude -p` headless once per (candidate, arm), one after another, from /private/tmp,
and records the verdict, at_home, top reasons, token use, cost and time.

Permission mode is acceptEdits with a narrow --allowedTools: in dontAsk mode the v1 flow's
`CLI installed > file` redirect is refused even for an allowed command, while acceptEdits
allows it and still refuses every tool not listed (non-interactive, so nothing can be
approved by hand). Claude Code also protects ~/.claude, so the skill could not write its
report into its default run folder there. The fixed instruction (the same in both arms) asks it to pass
`fetch --out` a folder in /private/tmp instead. After each run that folder (it holds private
history) is moved into OUT/runs/<run>/run_dir, never into the repo.

  python3 evals/run_eval.py --out <evals dir> --arm old=<worktree> --arm new=<worktree> \
      --candidate https://github.com/github/spec-kit [--candidate ...] [--budget 15]
  python3 evals/run_eval.py --out <evals dir> --summarize
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ANSWERS = (
    "\n\nMy answers to your three questions, so you don't need to ask them:\n"
    "1. What do you hope this skill fixes? stop re-planning the same work twice\n"
    "2. How much extra cost per session is fine? a little (about 5%)\n"
    "3. In 2 weeks, how would you know it worked? fewer sessions where I re-explain the plan\n"
    "Do not open a browser or the page; write the files and give me the paths.\n"
    "Run fetch with `--out /private/tmp/wehave-eval-run` so the run folder is there."
)
# Only what the skill uses: read the digest and outputs, write the draft report, run the CLI,
# find it (ls, find) and get today's date.
TOOLS = ["Read", "Write", "Bash(python3:*)", "Bash(ls:*)", "Bash(find:*)", "Bash(date:*)"]
RUN = Path("/private/tmp/wehave-eval-run")


def slug(link):
    return link.rstrip("/").split("/")[-1]


def run_one(link, arm, plugin_dir, out, model, n):
    rid = f"{slug(link)}-{arm}-{n}"
    rdir = out / "runs" / rid
    rdir.mkdir(parents=True, exist_ok=True)
    cmd = ["claude", "-p", f"/we-have-it-at-home {link}{ANSWERS}", "--model", model,
           "--plugin-dir", str(plugin_dir), "--output-format", "stream-json", "--verbose",
           "--no-session-persistence", "--permission-mode", "acceptEdits", "--strict-mcp-config",
           "--add-dir", str(plugin_dir), "--allowedTools", *TOOLS]
    if RUN.exists():
        raise SystemExit(f"{RUN} exists from an earlier run; move it away first.")
    t0 = time.time()
    with open(rdir / "stream.jsonl", "w") as f, open("/dev/null") as devnull:
        p = subprocess.run(cmd, cwd="/private/tmp", stdin=devnull, stdout=f,
                           stderr=subprocess.PIPE, text=True, timeout=1800)
    wall = time.time() - t0
    (rdir / "stderr.txt").write_text(p.stderr or "")
    rec = parse_stream(rdir / "stream.jsonl")
    rec.update({"id": rid, "candidate": slug(link), "link": link, "arm": arm, "n": n,
                "exit": p.returncode, "wall_s": round(wall, 1)})
    rec["used_out"] = RUN.is_dir()
    st = subprocess.run(["git", "-C", str(plugin_dir), "status", "--porcelain"],
                        capture_output=True, text=True)
    rec["plugin_dir_clean"] = st.returncode == 0 and not st.stdout.strip()
    if RUN.is_dir():
        dest = rdir / "run_dir"
        shutil.move(str(RUN), str(dest))
        rec.update(read_report(dest))
    (rdir / "record.json").write_text(json.dumps(rec, indent=1))
    return rec


def parse_stream(path):
    """Usage, cost, peak context and candidate files read, from a stream-json transcript."""
    rec = {"reads": [], "bash": [], "peak_context": 0, "turns": 0}
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "assistant":
            msg = ev.get("message") or {}
            u = msg.get("usage") or {}
            ctx = (u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                   + u.get("cache_creation_input_tokens", 0))
            rec["peak_context"] = max(rec["peak_context"], ctx)
            for b in msg.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    inp = b.get("input") or {}
                    if b.get("name") == "Read":
                        rec["reads"].append(inp.get("file_path", ""))
                    elif b.get("name") == "Bash":
                        rec["bash"].append(str(inp.get("command", ""))[:200])
        elif ev.get("type") == "result":
            u = ev.get("usage") or {}
            rec.update({
                "result": ev.get("result") or "",
                "is_error": ev.get("is_error"),
                "turns": ev.get("num_turns"),
                "duration_ms": ev.get("duration_ms"),
                "cost_usd": ev.get("total_cost_usd"),
                "input_tokens": u.get("input_tokens", 0),
                "cache_creation_input_tokens": u.get("cache_creation_input_tokens", 0),
                "cache_read_input_tokens": u.get("cache_read_input_tokens", 0),
                "output_tokens": u.get("output_tokens", 0),
                "model_usage": ev.get("modelUsage"),
            })
    rec["total_input_tokens"] = (rec.get("input_tokens", 0) + rec.get("cache_creation_input_tokens", 0)
                                 + rec.get("cache_read_input_tokens", 0))
    rec["candidate_reads"] = [r for r in rec["reads"] if "/candidate/" in r]
    return rec


def read_report(run_dir):
    try:
        r = json.loads((run_dir / "report.json").read_text())
    except (OSError, ValueError):
        return {"verdict": None}
    v = r.get("verdict") or {}
    return {"verdict": v.get("kind"), "swap_remove": v.get("swap_remove"),
            "at_home": sorted(a.get("name", "") for a in r.get("at_home") or []),
            "reasons": (v.get("reasons") or [])[:2],
            "adds": (r.get("candidate") or {}).get("adds"),
            "keywords": (r.get("history") or {}).get("keywords")}


def records(out):
    recs = []
    for f in sorted((out / "runs").glob("*/record.json")):
        recs.append(json.loads(f.read_text()))
    return recs


def summarize(out):
    rows = ["| candidate | arm | n | verdict | at_home | input tokens (all) | peak context | output | cost $ | s | candidate files read |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(records(out), key=lambda r: (r["candidate"], r["n"], r["arm"] != "old")):
        rows.append("| {candidate} | {arm} | {n} | {v} | {ah} | {ti:,} | {pc:,} | {ot:,} | {c:.2f} | {s:.0f} | {nr} |".format(
            candidate=r["candidate"], arm=r["arm"], n=r["n"], v=r.get("verdict"),
            ah=", ".join(r.get("at_home") or []) or "-", ti=r.get("total_input_tokens", 0),
            pc=r.get("peak_context", 0), ot=r.get("output_tokens", 0), c=r.get("cost_usd") or 0,
            s=r.get("wall_s", 0), nr=len(r.get("candidate_reads") or [])))
    total = sum(r.get("cost_usd") or 0 for r in records(out))
    return "\n".join(rows) + f"\n\nTotal cost: ${total:.2f}\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--arm", action="append", default=[], help="name=plugin dir")
    ap.add_argument("--candidate", action="append", default=[])
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--repeat", type=int, default=1, help="run number to record (1, 2, ...)")
    ap.add_argument("--budget", type=float, default=15.0)
    ap.add_argument("--summarize", action="store_true")
    a = ap.parse_args(argv)
    out = Path(a.out).expanduser().resolve()
    if a.summarize:
        print(summarize(out))
        return 0
    arms = [x.split("=", 1) for x in a.arm]
    for link in a.candidate:
        for name, d in arms:
            spent = sum(r.get("cost_usd") or 0 for r in records(out))
            if spent >= a.budget:
                print(f"budget reached: ${spent:.2f}", file=sys.stderr)
                return 1
            rec = run_one(link, name, Path(d).expanduser().resolve(), out, a.model, a.repeat)
            print(json.dumps({k: rec.get(k) for k in ("id", "verdict", "at_home", "cost_usd",
                                                     "total_input_tokens", "peak_context",
                                                     "wall_s", "exit")}), flush=True)
    print(summarize(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())

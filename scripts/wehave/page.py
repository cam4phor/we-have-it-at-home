"""Render the result page: one self-contained HTML file, no external requests."""
import copy
import getpass
import re
from html import escape
from pathlib import Path

DISPLAY = '"Big Shoulders Display","Big Shoulders",Impact,"Arial Narrow",system-ui,sans-serif'

CSS = """
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:#F4EFE6;color:#211F1C;
font:18px/1.5 "Atkinson Hyperlegible Next","Atkinson Hyperlegible",system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:640px;margin:0 auto;padding:28px 18px 56px}
h1,h2,.num,.verdict{font-family:DISPLAY}
h1{font-weight:900;font-size:clamp(46px,14vw,88px);line-height:1;margin:8px 0 10px;text-transform:uppercase;letter-spacing:.01em}
.mark{width:96px;height:6px;background:#D97757;border-radius:2px;margin:0 0 6px}
h1,h2,.verdict,li,code,p{overflow-wrap:anywhere}
h2{font-weight:800;font-size:26px;text-transform:uppercase;margin:0 0 10px;letter-spacing:.02em}
.under{font-size:20px;color:#6E665B;margin:14px 0 0}
.card{background:#FBF8F2;border-radius:14px;padding:18px;margin:16px 0;box-shadow:0 1px 3px rgba(33,31,28,.08),0 6px 18px rgba(33,31,28,.05)}
.verdict{font-weight:900;font-size:clamp(28px,8.5vw,40px);line-height:1.05;text-transform:uppercase;margin:0 0 8px}
.soft{color:#6E665B}
ul{margin:8px 0;padding-left:22px}li{margin:4px 0}
code{font-family:"Atkinson Hyperlegible Mono",ui-monospace,Menlo,Consolas,monospace;font-size:.88em}
.stats{display:grid;grid-template-columns:repeat(2,1fr);gap:10px;margin:8px 0}
.stat{background:#F4EFE6;border:1px solid #D3CABB;border-radius:10px;padding:10px 12px}
.num{font-weight:900;font-size:38px;line-height:1;display:block}
.lab{color:#6E665B;font-size:14px}
button{font:inherit;font-weight:700;background:#FBF8F2;color:#211F1C;border:2px solid #211F1C;border-radius:10px;padding:10px 16px;min-height:44px;cursor:pointer}
.limits{color:#6E665B;font-size:15px}
.note{border-left:4px solid #D3CABB;padding-left:12px}
[data-private]{display:none}
body.show [data-private]{display:revert}

a{color:inherit}
@media(min-width:700px){main{padding-top:56px}.stats{grid-template-columns:repeat(4,1fr)}}
""".replace("DISPLAY", DISPLAY)

JS = ("var b=document.getElementById('reveal');if(b)b.onclick=function(){"
      "var s=document.body.classList.toggle('show');"
      "this.textContent=s?'Hide details':'Show details'}")


def e(v):
    return escape(str(v if v is not None else ""), quote=True)


def _lis(items, private=False):
    attr = " data-private" if private else ""
    return "".join(f"<li{attr}>{e(i)}</li>" for i in items)


def _stat(n, label):
    return f'<div class="stat"><span class="num">{e(n)}</span><span class="lab">{e(label)}</span></div>'


def _n(count, word, plural=None):
    """'1 session', '3 sessions'."""
    try:
        one = int(count) == 1
    except (TypeError, ValueError):
        one = False
    return f"{count} {word if one else (plural or word + 's')}"


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _word(count, word, plural=None):
    return _n(count, word, plural).split(" ", 1)[1]


FIXED_LIMITS = ("Correlation, not proof.",
                "Claude Code keeps logs 30 days by default; yours go back {days}.",
                "Effects without a skill call are not seen.")
# Older reports carried these; the page now always states the fixed three itself.
_OLD_LIMITS = ("Logs usually cover about 30 days.",)


def _norm(text):
    return " ".join(str(text).lower().split()).rstrip(".")


def _limits(report, days):
    fixed = [FIXED_LIMITS[0], FIXED_LIMITS[1].format(days=_n(days, "day")), FIXED_LIMITS[2]]
    seen = {_norm(x) for x in fixed + list(_OLD_LIMITS)}
    extra = []
    for x in report.get("limits") or []:
        if isinstance(x, str) and x.strip() and _norm(x) not in seen:
            seen.add(_norm(x))
            extra.append(x)
    return fixed + extra


_GENERIC_NAMES = frozenset("""code src app apps home life data dev work projects project repos repo
test tests docs tmp temp web site api lib notes scripts tools main build design plan plans studio lab
reels private desktop documents downloads""".split())


def _user_name():
    try:
        return getpass.getuser().lower()
    except Exception:
        return ""


def _hideable(name, user):
    """Only distinctive names (has - _ . digit or inner capital) are hidden; plain words would mangle text."""
    n = name.strip().lower()
    if len(n) < 4 or n in _GENERIC_NAMES or n == user:
        return False
    p = name.strip()
    return bool(re.search(r"[-_.0-9]", p) or re.search(r"[A-Z]", p[1:]))


def _hide_projects(report):
    """Copy of the report with project names replaced by "a project" in every visible free-text field.

    Matches whole names only (not inside a longer word), case-sensitive. The candidate's own
    name is public (it is the link), so it is never replaced.
    """
    r = copy.deepcopy(report)
    cand = str((r.get("candidate") or {}).get("name", ""))
    user = _user_name()
    names = [p for p in ((r.get("history") or {}).get("projects") or [])
             if isinstance(p, str) and p.strip() and p != cand and _hideable(p, user)]
    if not names:
        return r
    pat = re.compile(r"(?<![A-Za-z0-9_-])(?:"
                     + "|".join(re.escape(p) for p in sorted(names, key=len, reverse=True))
                     + r")(?![A-Za-z0-9_-])")

    def fix(v):
        return pat.sub("a project", v) if isinstance(v, str) else v

    c = r.get("candidate")
    if isinstance(c, dict):
        c["what_it_does"] = fix(c.get("what_it_does"))
        for sc in c.get("scripts") or []:
            if isinstance(sc, dict):
                sc["does"] = fix(sc.get("does"))
    v = r.get("verdict")
    if isinstance(v, dict) and isinstance(v.get("reasons"), list):
        v["reasons"] = [fix(x) for x in v["reasons"]]
    for a in r.get("at_home") or []:
        if isinstance(a, dict):
            a["why_same"] = fix(a.get("why_same"))
    if isinstance(r.get("answers"), dict):
        r["answers"] = {k: fix(x) for k, x in r["answers"].items()}
    if isinstance(r.get("limits"), list):
        r["limits"] = [fix(x) for x in r["limits"]]
    return r


def _verdict_word(v):
    kind = v.get("kind", "")
    if kind == "install":
        return "Install"
    if kind == "skip":
        return "Skip"
    if kind == "try":
        return f"Try for {v.get('try_days', 14)} days"
    if kind == "swap":
        return f"Swap: remove {v.get('swap_remove', '')}"
    return str(kind).title()


def render(report, out):
    out = Path(out)
    report = _hide_projects(report)
    c = report.get("candidate") or {}
    v = report.get("verdict") or {}
    at_home = report.get("at_home") or []
    h = report.get("history") or {}
    ans = report.get("answers") or {}
    adds = c.get("adds") or {}
    name = c.get("name", "")
    word = _verdict_word(v)
    parts = []

    if at_home:
        installed = ", ".join(a.get("name", "") for a in at_home)
        parts.append(f'<h1>We have {e(name)} at home.</h1><div class="mark"></div>'
                     f'<p class="under">The {e(name)} at home: {e(installed)}</p>')
    else:
        parts.append(f'<h1>{e(word)}</h1><div class="mark"></div>')
    if re.match(r"https?://", str(c.get("link") or "")):
        parts.append(f'<p class="soft"><a href="{e(c["link"])}">{e(name)}</a></p>')

    when = ""
    if v.get("kind") == "try" and v.get("check_on"):
        when = f'<p class="soft">Check on {e(v["check_on"])}.</p>'
    head = f'<p class="verdict">{e(word)}</p>' if at_home else ""
    parts.append(f'<section class="card">{head}'
                 f'<ul>{_lis(v.get("reasons") or [])}</ul>{when}</section>')

    if at_home:
        items = "".join(
            f'<li><b>{e(a.get("name"))}</b> <span class="soft">({e(a.get("source"))})</span>'
            f'<br>{e(a.get("why_same"))}</li>' for a in at_home)
        parts.append(f'<section class="card"><h2>You already have</h2><ul>{items}</ul></section>')

    fired = h.get("skills_fired") or []
    corr = h.get("corrections") or {}
    stats = "".join([
        _stat(h.get("sessions", 0), _word(h.get("sessions", 0), "session")),
        _stat(h.get("days", 0), _word(h.get("days", 0), "day of history", "days of history")),
        _stat(len(fired), "skills used"),
        _stat(corr.get("total", 0), "corrections"),
    ])
    hist = [f'<section class="card"><h2>How you work</h2><div class="stats">{stats}</div>']
    if fired:
        top = sorted((f for f in fired if isinstance(f, dict)),
                     key=lambda f: (-_int(f.get("sessions")), -_int(f.get("count")), str(f.get("name"))))
        hist.append("<ul>" + "".join(
            f'<li><code>{e(s.get("name"))}</code> {e(_n(s.get("count"), "time"))} in '
            f'{e(_n(s.get("sessions"), "session"))}</li>' for s in top[:5]) + "</ul>")
    if h.get("matched_moments"):
        n = h["matched_moments"]
        line = _n(n, "prompt")
        if h.get("matched_sessions"):
            line += " in " + _n(h["matched_sessions"], "session")
        line += " matches" if str(n) == "1" else " match"
        kws = [k for k in h.get("keywords") or [] if isinstance(k, str)]
        line += (": " + ", ".join(kws)) if kws else " what this does."
        hist.append(f"<p>{e(line)}</p>")
    if h.get("projects"):
        hist.append('<p class="soft" data-private>Projects: '
                    + ", ".join(e(p) for p in h["projects"]) + "</p>")
    if h.get("snippets"):
        hist.append(f'<p class="soft" data-private>Moments that matched</p><ul>{_lis(h["snippets"], True)}</ul>')
    if h.get("first_prompts"):
        hist.append(f'<p class="soft" data-private>How your sessions start</p>'
                    f'<ul>{_lis(h["first_prompts"], True)}</ul>')
    if h.get("projects") or h.get("snippets") or h.get("first_prompts"):
        hist.append('<button id="reveal" type="button">Show details</button>')
    hist.append("</section>")
    parts.append("".join(hist))

    plain = [_stat(adds.get(k, 0), lab) for k, lab in (
        ("skills", "skills"), ("commands", "commands"), ("hooks", "hooks"),
        ("mcp_servers", "tool servers"), ("always_on_tokens", "tokens in every session"))]
    scr = "".join(f'<li><code>{e(s.get("path"))}</code> {e(s.get("does"))}</li>'
                  for s in c.get("scripts") or [])
    parts.append(f'<section class="card"><h2>What it would add</h2><p>{e(c.get("what_it_does"))}</p>'
                 f'<div class="stats">{"".join(plain)}</div>'
                 + (f"<ul>{scr}</ul>" if scr else "") + "</section>")

    parts.append('<section class="card"><h2>Your answers</h2><ul>'
                 f'<li><b>Hope it fixes:</b> {e(ans.get("fixes"))}</li>'
                 f'<li><b>Extra cost that is fine:</b> {e(ans.get("cost_ok"))}</li>'
                 f'<li><b>Worked if:</b> {e(ans.get("success_signal"))}</li></ul></section>')

    note = ""
    if not h.get("enough_history"):
        note = '<p class="note">Not enough history yet; this verdict leans on your answers.</p>'
    parts.append(f'<section class="card limits"><h2>Limits</h2>{note}'
                 f'<ul>{_lis(_limits(report, h.get("days", 0)))}</ul></section>')

    doc = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>We have it at home: {e(name)}</title><style>{CSS}</style></head>'
           f'<body><main>{"".join(parts)}</main><script>{JS}</script></body></html>')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    return out


def _m(v):
    """Make user-supplied text safe in markdown: one line, no HTML, tables or code spans."""
    t = " ".join(str(v if v is not None else "").split())
    for ch in ("<", ">", "|", "`", "[", "]", "!"):
        t = t.replace(ch, "\\" + ch)
    return re.sub(r"^(\s*)#", r"\1\\#", t)


def render_md(report, out):
    """Plain GitHub-flavoured markdown report. Never includes projects, snippets or first prompts."""
    out = Path(out)
    report = _hide_projects(report)
    c = report.get("candidate") or {}
    v = report.get("verdict") or {}
    at_home = report.get("at_home") or []
    h = report.get("history") or {}
    ans = report.get("answers") or {}
    adds = c.get("adds") or {}
    name = c.get("name", "")
    word = _verdict_word(v)
    L = []

    if at_home:
        installed = ", ".join(a.get("name", "") for a in at_home)
        L += [f"# We have {_m(name)} at home.", "", f"The {_m(name)} at home: {_m(installed)}", ""]
    else:
        L += [f"# {_m(word)}", ""]
    link = str(c.get("link") or "")
    if re.match(r"https?://[^\s<>()\[\]`|]+$", link):
        L += [f"[{_m(name)}]({link})", ""]
    elif link:
        L += [_m(link), ""]

    if at_home:
        L += [f"**{_m(word)}**", ""]
    L += [f"- {_m(r)}" for r in v.get("reasons") or []]
    if v.get("kind") == "try" and v.get("check_on"):
        L += ["", f"Check on {_m(v['check_on'])}."]
    L.append("")

    if at_home:
        L += ["## You already have", ""]
        for a in at_home:
            L.append(f"- **{_m(a.get('name'))}** ({_m(a.get('source'))}): {_m(a.get('why_same'))}")
        L.append("")

    fired = h.get("skills_fired") or []
    corr = h.get("corrections") or {}
    L += ["## How you work", "",
          f"- {_n(h.get('sessions', 0), 'session')}",
          f"- {_n(h.get('days', 0), 'day of history', 'days of history')}",
          f"- {len(fired)} skills used",
          f"- {corr.get('total', 0)} corrections", ""]
    if fired:
        top = sorted((f for f in fired if isinstance(f, dict)),
                     key=lambda f: (-_int(f.get("sessions")), -_int(f.get("count")), str(f.get("name"))))
        L += [f"- `{str(s.get('name')).replace('`', '')}` {_m(_n(s.get('count'), 'time'))} in "
              f"{_m(_n(s.get('sessions'), 'session'))}" for s in top[:5]] + [""]
    if h.get("matched_moments"):
        n = h["matched_moments"]
        line = _n(n, "prompt")
        if h.get("matched_sessions"):
            line += " in " + _n(h["matched_sessions"], "session")
        line += " matches" if str(n) == "1" else " match"
        kws = [k for k in h.get("keywords") or [] if isinstance(k, str)]
        line += (": " + ", ".join(kws)) if kws else " what this does."
        L += [_m(line), ""]

    L += ["## What it would add", "", _m(c.get("what_it_does")), "",
          f"- {_n(adds.get('skills', 0), 'skill')}",
          f"- {_n(adds.get('commands', 0), 'command')}",
          f"- {_n(adds.get('hooks', 0), 'hook')}",
          f"- {_n(adds.get('mcp_servers', 0), 'tool server')}",
          f"- {adds.get('always_on_tokens', 0)} tokens in every session", ""]
    L += [f"- `{str(s.get('path')).replace('`', '')}`: {_m(s.get('does'))}"
          for s in c.get("scripts") or [] if isinstance(s, dict)]
    if c.get("scripts"):
        L.append("")

    L += ["## Your answers", "",
          f"- **Hope it fixes:** {_m(ans.get('fixes'))}",
          f"- **Extra cost that is fine:** {_m(ans.get('cost_ok'))}",
          f"- **Worked if:** {_m(ans.get('success_signal'))}", ""]

    L += ["## Limits", ""]
    if not h.get("enough_history"):
        L += ["Not enough history yet; this verdict leans on your answers.", ""]
    L += [f"- {_m(x)}" for x in _limits(report, h.get("days", 0))]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    return out

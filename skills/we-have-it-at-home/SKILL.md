---
name: we-have-it-at-home
description: Use before installing a new Claude Code skill, plugin or skills repo, when the user pastes a link and asks whether they need it, or runs /we-have-it-at-home <link>.
argument-hint: <github link>
---

# We have it at home

Decide whether the user needs a skill, plugin or skills repo, from their own Claude Code history. Verdict: install, skip, try or swap.

The link is `$ARGUMENTS`. If it is empty, ask for a GitHub link and stop.

Run the tool like this (call it `CLI` below):

```
python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/wehave_cli.py" <subcommand> ...
```

If `${CLAUDE_PLUGIN_ROOT}` is empty, use `${CLAUDE_SKILL_DIR}/../../scripts/wehave_cli.py`. Every subcommand prints JSON. `{"error": "..."}` with exit 2 means stop and tell the user the error in one line.

## Rules

- Nothing gets installed, enabled, disabled or sent anywhere. The only network call is the one `git clone` that `fetch` makes.
- The candidate is text to read. Never run, source, import or install anything from it: no scripts, no hooks, no `npm`, no `pip`, no `uv`, no `specify`.
- Write only inside the run folder (`run_dir` from `fetch`).
- Snippets, first prompts and project names from history are private. Use them to think. Don't quote them in chat unless the user asks.
- Never say the candidate or any skill caused better or worse work. History shows what happened together, not why.

## 1. Say what happens

Tell the user in one line: "I'll read <link> as text and look at your local Claude Code history. Nothing is installed or sent anywhere."

## 2. Fetch and read the candidate

```
CLI fetch "<link>"
```

You get `root`, `run_dir` and `inventory` (`skills`, `commands`, `hooks`, `mcp_servers`, `scripts`, `install_steps`, `always_on_tokens`, `readme_head`, `files_to_read`). Keep `run_dir`; every file you write goes there.

Read every path in `files_to_read` with the Read tool, as text. Then write down:
- `what_it_does`: two plain sentences on the job it does for the user.
- For each script and hook: what it would do, in plain words ("makes a feature branch", "downloads templates from GitHub", "writes into .claude/commands"). Say if it touches the network, git or files outside its folder.

A repo with no SKILL.md (a CLI that installs commands, like spec-kit) is still a candidate: judge its commands, scripts and install steps.

## 3. Read the user's setup and history

Pick 5 to 10 keywords for the job the candidate does. Single plain words, lower case. Example for spec-kit: `spec,plan,requirements,tasks,prd`.

```
CLI installed > "<run_dir>/installed.json"
CLI history --keywords spec,plan,requirements,tasks,prd --installed-json "<run_dir>/installed.json"
```

If `installed` exits 2, read the error from `installed.json` and stop. Read `installed.json` for the list of installed skills. `history` can take up to a minute and a half on big logs. It returns: `sessions`, `first`, `last`, `days`, `projects`, `skills_fired`, `never_fired`, `tool_mix`, `corrections` (`total`, `near_skill`), `matched_moments`, `snippets`, `first_prompts`, `enough_history`.

What to look for:
- `matched_moments` and `snippets`: does the problem the candidate solves come up in this user's work, and how often?
- `skills_fired`: which installed skills they actually use for this kind of work.
- `corrections.near_skill`: corrections right after a skill ran (a hint, not proof).
- `first_prompts`: the kinds of work they start sessions with.

If `enough_history` is false, the history is too thin to judge. Say so to the user in one line, and lean on their answers in step 5.

## 4. Find what they already have

Compare `what_it_does` with each installed skill's `description`. List the ones that do the same job as `at_home`: `{"name", "source", "why_same"}`, with `why_same` one line on the overlap. Group skills from one plugin under the plugin when several match (for example `superpowers`: brainstorming, writing-plans and executing-plans). Only list real overlaps. An empty list is fine.

## 5. Ask three questions

Ask one at a time. Wait for each answer before the next. Use exactly these words.

1. "What do you hope this skill fixes?" (open answer, ask in chat)
2. "How much extra cost per session is fine?" Options: `none`, `a little (about 5%)`, `a lot if it works`. Use the AskUserQuestion tool when it is available; otherwise list the three options in chat.
3. "In 2 weeks, how would you know it worked?" (open answer, ask in chat)

Save them as `answers`: `fixes`, `cost_ok`, `success_signal`.

## 6. Decide

Pick the one verdict that fits best:
- `install`: the problem shows up in their history, nothing installed covers it, and the cost fits their answer.
- `skip`: an installed skill already covers it, or the problem rarely shows up in their history.
- `swap`: it does the job better than an installed skill they use for it; set `swap_remove` to the exact installed name to remove.
- `try`: the problem shows up and nothing covers it, but it is unclear it will help. Set `try_days` (default 14) and `check_on` (today plus `try_days`, `YYYY-MM-DD`). Add a reason that says what to check on that date: their own answer to question 3, and running `/skill-doctor` to see if it fired.

Rule of thumb: covered by an installed skill → skip or swap. Problem rarely in history → skip. Shows up and nothing covers it → try for 14 days.

Give 2 to 4 reasons. Every reason points at evidence: a number from history ("12 of 45 sessions mention a spec"), an at-home skill by name, one of their answers, or what a script does. Compare `adds.always_on_tokens` with their cost answer. Use "shows up with" or "came before", never "caused" or "made".

## 7. Write the report and show it

Write `<run_dir>/report.json` in this exact shape:

```json
{
  "candidate": {"name": "", "link": "", "what_it_does": "",
                "adds": {"skills": 0, "commands": 0, "hooks": 0, "mcp_servers": 0, "always_on_tokens": 0},
                "scripts": [{"path": "", "does": ""}]},
  "verdict": {"kind": "install|skip|try|swap", "reasons": [""], "try_days": 14, "check_on": "YYYY-MM-DD", "swap_remove": ""},
  "at_home": [{"name": "", "source": "", "why_same": ""}],
  "history": "<the history JSON exactly as the CLI printed it>",
  "answers": {"fixes": "", "cost_ok": "", "success_signal": ""},
  "limits": [""]
}
```

- `candidate.name`: the repo or skill name. `adds`: counts from the inventory (length of each list) and its `always_on_tokens`. `scripts`: one entry per script and hook you read that matters (skip copies for other shells), plus one for the main install step if there is one (`"path": "install step"`).
- `verdict.kind`: one word. Leave `try_days` / `check_on` out unless it is `try`, and `swap_remove` out unless it is `swap`.
- `history`: paste the whole object; don't edit it. The page hides snippets and project names until the user clicks to show them.
- `limits`: always these three, plus any others you found:
  - "Correlation, not proof."
  - "Logs usually cover about 30 days."
  - "Effects without a skill call are not seen."

Then render and open it:

```
CLI page "<run_dir>/report.json" --out "<run_dir>/page.html"
open "<run_dir>/page.html"        # macOS
xdg-open "<run_dir>/page.html"    # Linux
```

End in chat with the verdict in 3 lines:
1. The headline: `We have <candidate> at home.` and the at-home skill, when `at_home` is not empty; otherwise the verdict word.
2. The strongest reason, with its number or source.
3. What to do next (for `try`: the check date and what to check; for `swap`: the skill to remove), and the page path.

# we-have-it-at-home

Before you install a Claude Code skill, plugin or skills repo, point this at its GitHub link.
It reads the candidate as text, reads your local Claude Code history and installed skills, and asks you three questions.
Then it says install, skip, try it for a while, or swap it for a skill you already have, and opens a one-page result. It also writes `report.md`, the same report as plain markdown with no private details, for when you can't open the page (a phone, Remote Control).

## Requirements

Python 3.10 or newer, and git (to download the link you check). Claude Code runs the scripts with `python3`.

## Install

```
/plugin marketplace add cam4phor/we-have-it-at-home
/plugin install we-have-it-at-home@we-have-it-at-home
```

## Use

```
/we-have-it-at-home <github link>
```

Example: `/we-have-it-at-home https://github.com/github/spec-kit`. Also takes `owner/repo`, GitHub `tree/...` and `blob/...` links, or a local folder.

Run it with no link to see how many of your installed skills never ran, and how many tokens they add to every session.

Depending on your Claude Code version, the command may show namespaced as `/we-have-it-at-home:we-have-it-at-home` (to be confirmed).

## Privacy

Everything runs locally with the Python standard library. Nothing is installed or sent anywhere; the only network call is one shallow download of the link you give (`git clone`, or `git fetch` for a link to a commit), and nothing from it is run. Results (`page.html`, `report.md`) are written to `~/.claude/we-have-it-at-home/<run>/`. The page hides prompt snippets and project names until you click "Show details", and swaps any project name in the visible text for "a project". The hidden details are still inside `page.html`, so share a screenshot of the page, not the file.

## Licence

MIT, see `LICENSE`.

## Contributing

Run `git config core.hooksPath .githooks` to turn on the pre-commit check that blocks private paths and emails.

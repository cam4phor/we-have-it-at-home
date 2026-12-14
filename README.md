# we-have-it-at-home

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](#requirements)
[![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-D97757)](#install)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](#what-it-does-to-your-files)

**Before you install another Claude Code skill, check whether you already have it.**

Give it the GitHub link of a skill, plugin or skills repo. It reads that repo, reads your own Claude Code history and
the skills you already have, asks you three short questions, and gives one verdict: **install**, **skip**, **try it
for a while**, or **swap it** for something you already have.

## Install

In Claude Code, run these two commands:

```
/plugin marketplace add cam4phor/we-have-it-at-home
/plugin install we-have-it-at-home@we-have-it-at-home
```

## Use

```
/we-have-it-at-home:we-have-it-at-home https://github.com/github/spec-kit
```

It also takes `owner/repo`, GitHub `tree/...` and `blob/...` links, and local folders.

Run it with no link to see how many of your installed skills have never run, and how many tokens they add to every
session.

A check takes a few minutes. At the end it opens a one-page result in your browser and writes the same result as
plain markdown (`report.md`) for when you can't open a page, for example on your phone.

## What it does to your files

- **Reads, never changes:** your Claude Code history (`~/.claude/projects/`), your settings, and the skills and
  plugins you have installed.
- **Downloads one thing:** a shallow copy of the link you give it (`git clone --depth 1`, no submodules, no Git LFS
  files, links saved as plain files, no git hooks). The scripts never install or run anything from that copy.
- **Writes only to its own folder:** each check gets `~/.claude/we-have-it-at-home/<date-time>/`, holding the
  downloaded copy, the result page (`page.html`), `report.md`, and the working files behind them.
- **The scripts send nothing anywhere:** they use only the Python standard library and make no network calls
  besides that one download.
- **Claude reads short excerpts of your history:** to judge how you work, Claude sees short, scrubbed excerpts of
  your past prompts, so they go wherever your Claude Code session goes. Secrets are masked on a best-effort basis.
- **Private details on the page:** prompt snippets and project names sit behind "Show details", but they are still
  inside `page.html`, so share a screenshot, not the file. `report.md` is written without the snippet and project
  lists. Claude is told not to name your projects in its reasons, and distinctive project names are swapped for
  "a project", but a plain-word project name could still appear.

## Limits

- The repo you check is untrusted text. If it contains instructions aimed at Claude, the skill tells Claude to
  ignore them and tell you, but that is an instruction to Claude, not a guarantee. Read any command Claude asks
  to run that is not `wehave_cli.py`, and don't run this in a session that skips permission prompts.
- The verdict comes from patterns in your own history. It shows what happened together, not what caused what.

## Remove

```
/plugin uninstall we-have-it-at-home@we-have-it-at-home
/plugin marketplace remove we-have-it-at-home
```

Then delete `~/.claude/we-have-it-at-home/` if you want the past results gone too.

## Requirements

- Claude Code with plugin support
- Python 3.9 or newer, available as `python3` (the one built into macOS works)
- git

Tested on macOS.

## Development

Run the tests from the repo folder:

```
python3 -m unittest
```

Run `git config core.hooksPath .githooks` to turn on the pre-commit check that blocks private paths and emails.

## Licence

MIT, see [LICENSE](LICENSE).

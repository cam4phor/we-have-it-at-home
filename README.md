# we-have-it-at-home

Point it at a GitHub skill or plugin and it reads your local Claude Code history, then tells you whether to install it, skip it, try it for a while, or swap it for a skill you already have. Everything runs locally with the Python standard library; the only network call is one shallow `git clone` of the link you give.

Install: `/plugin marketplace add chiragvaswani/we-have-it-at-home` then `/plugin install we-have-it-at-home`. Use: `/we-have-it-at-home <link>`.

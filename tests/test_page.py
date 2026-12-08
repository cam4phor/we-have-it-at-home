import copy
import json
import re
import tempfile
import unittest
from pathlib import Path

from wehave import page

FIX = Path(__file__).parent / "fixtures"


def load():
    return json.loads((FIX / "report.json").read_text())


def build(report):
    with tempfile.TemporaryDirectory() as d:
        out = page.render(report, Path(d) / "page.html")
        return out.read_text()


class PageTests(unittest.TestCase):
    def test_meme_headline(self):
        html = build(load())
        self.assertIn("We have spec-kit at home.", html)
        self.assertIn("The spec-kit at home: superpowers", html)

    def test_verdict_without_at_home(self):
        r = load()
        r["at_home"] = []
        r["verdict"]["kind"] = "install"
        html = build(r)
        self.assertNotIn("at home", html.split("</style>")[1])
        self.assertIn("Install", html)

    def test_verdict_words(self):
        r = load()
        r["verdict"].update(kind="try", try_days=14, check_on="2026-12-22")
        self.assertIn("Try for 14 days", build(r))
        r["verdict"]["kind"] = "swap"
        self.assertIn("Swap: remove superpowers:writing-plans", build(r))

    def test_share_mode_hides_private(self):
        r = load()
        html = build(r)
        self.assertRegex(html, r"\[data-private\]\s*\{[^}]*display:\s*none")
        body = html.split("<body", 1)[1]
        for s in r["history"]["snippets"] + r["history"]["first_prompts"] + r["history"]["projects"]:
            for m in re.finditer(re.escape(s), body):
                before = body[:m.start()]
                tag = before[before.rfind("<"):]
                self.assertIn("data-private", tag, s)
        self.assertIn("Show details", html)

    def test_escapes_html(self):
        r = load()
        r["verdict"]["reasons"] = ["<script>alert(1)</script>"]
        html = build(r)
        self.assertNotIn("<script>alert(1)", html)
        self.assertIn("&lt;script&gt;alert(1)", html)

    def test_no_external_urls(self):
        html = build(load())
        for m in re.finditer(r'(?:src|href)="(http[^"]*)"', html):
            self.assertEqual(m.group(1), "https://github.com/github/spec-kit")
        self.assertNotIn("@import", html)
        self.assertNotIn("url(http", html)

    def test_not_enough_history_line(self):
        r = load()
        self.assertNotIn("Not enough history yet", build(r))
        r["history"]["enough_history"] = False
        self.assertIn("Not enough history yet; this verdict leans on your answers.", build(r))

    def test_single_terracotta_mark(self):
        for at_home in (True, False):
            r = load()
            if not at_home:
                r["at_home"] = []
            html = build(r)
            self.assertEqual(html.count("#D97757"), 1)
            self.assertEqual(html.count('class="mark"'), 1)
            self.assertNotRegex(html, r"h1\s*span")

    def test_projects_label_private(self):
        body = build(load()).split("<body", 1)[1]
        i = body.index("Projects:")
        self.assertIn("data-private", body[body.rfind("<", 0, i):i])

    def test_verdict_word_once_without_at_home(self):
        r = load()
        r["at_home"] = []
        r["verdict"]["kind"] = "skip"
        body = build(r).split("<body", 1)[1]
        self.assertEqual(body.count("Skip"), 1)

    def test_no_button_without_private_content(self):
        r = load()
        r["history"].update(projects=[], snippets=[], first_prompts=[])
        html = build(r)
        self.assertNotIn('id="reveal"', html)
        self.assertIn('id="reveal"', build(load()))

    def test_long_names_wrap(self):
        self.assertIn("overflow-wrap:anywhere", build(load()))


if __name__ == "__main__":
    unittest.main()

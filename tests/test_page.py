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

    def test_only_web_links_are_linked(self):
        r = load()
        r["candidate"]["link"] = "javascript:alert(1)"
        self.assertNotIn("javascript:", build(r))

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

    def test_narrow_screen_rules(self):
        # 390px phones: long words wrap and the big type scales down with the width.
        css = page.CSS.replace(" ", "")
        self.assertRegex(css, r"\.verdict,[^{]*\{overflow-wrap:anywhere\}|h1,h2,\.verdict[^{]*\{overflow-wrap:anywhere")
        self.assertRegex(css, r"\.verdict\{[^}]*font-size:clamp\(")
        self.assertRegex(css, r"h1\{[^}]*font-size:clamp\(")

    def test_how_you_work_sorted_by_sessions_then_count(self):
        r = load()
        r["history"]["skills_fired"] = [
            {"name": "busy-once", "count": 30, "sessions": 1, "last": "", "slash": 0},
            {"name": "steady", "count": 4, "sessions": 4, "last": "", "slash": 0},
            {"name": "steady-more", "count": 9, "sessions": 4, "last": "", "slash": 0}]
        body = build(r).split("<body", 1)[1]
        order = [body.index(n + "</code>") for n in ("steady-more", "steady", "busy-once")]
        self.assertEqual(order, sorted(order))

    def visible(self, html):
        """Body text outside data-private elements and outside tags."""
        body = html.split("<body", 1)[1]
        body = re.sub(r"<(\w+)[^>]*data-private[^>]*>.*?</\1>", "", body, flags=re.S)
        return re.sub(r"<[^>]+>", " ", body)

    def test_project_names_never_visible(self):
        r = load()
        r["history"]["projects"] = ["acme-client", "zed-corp", "spec-kit"]
        r["verdict"]["reasons"] = ["Most acme-client sessions start with a plan.", "zed-corp: no specs."]
        r["at_home"][0]["why_same"] = "Used in acme-client for planning."
        r["candidate"]["what_it_does"] = "Plans work like acme-client does."
        r["candidate"]["scripts"][0]["does"] = "Writes into zed-corp."
        r["answers"]["fixes"] = "acme-client features start unclear."
        r["limits"] = ["Seen mostly in zed-corp."]
        html = build(r)
        vis = self.visible(html)
        self.assertNotIn("acme-client", vis)
        self.assertNotRegex(vis, r"zed-corp")
        self.assertIn("Most a project sessions start with a plan.", vis)
        self.assertIn("a project: no specs.", vis)
        self.assertIn("Seen mostly in a project.", vis)
        self.assertIn("We have spec-kit at home.", html)  # the candidate's own name is public
        self.assertIn("acme-client", html.split("<body", 1)[1])  # still in the hidden list

    def test_generic_project_names_are_kept(self):
        r = load()
        r["history"]["projects"] = ["code", "life", "million-chat", "abc", "Code", "reviews", "MyApp"]
        r["verdict"]["reasons"] = ["Before Claude writes code.", "Real life, abc and million-chat.", "Reviews of MyApp."]
        vis = self.visible(build(r))
        self.assertIn("Before Claude writes code.", vis)
        self.assertIn("Real life, abc and a project.", vis)
        self.assertIn("Reviews of a project.", vis)

    def test_home_folder_name_is_kept(self):
        import getpass
        from unittest import mock
        r = load()
        r["history"]["projects"] = ["chirag-vas"]
        r["verdict"]["reasons"] = ["Hi chirag-vas."]
        with mock.patch.object(getpass, "getuser", return_value="chirag-vas"):
            self.assertIn("Hi chirag-vas.", self.visible(build(r)))

    def test_project_name_inside_a_word_is_kept(self):
        r = load()
        r["history"]["projects"] = ["pla"]
        r["verdict"]["reasons"] = ["A plain plan."]
        self.assertIn("A plain plan.", build(r))

    def test_limits_always_three_then_extras(self):
        r = load()
        r["limits"] = ["Correlation, not proof.", "Logs usually cover about 30 days.",
                       "Effects without a skill call are not seen.", "Keyword counts are rough.",
                       "Keyword counts are rough."]
        html = build(r)
        lim = html.split("<h2>Limits</h2>", 1)[1]
        self.assertEqual(lim.count("Correlation, not proof."), 1)
        self.assertEqual(lim.count("Effects without a skill call are not seen."), 1)
        self.assertIn("Claude Code keeps logs 30 days by default; yours go back 33 days.", lim)
        self.assertNotIn("Logs usually cover about 30 days.", lim)
        self.assertEqual(lim.count("Keyword counts are rough."), 1)
        self.assertLess(lim.index("Effects without"), lim.index("Keyword counts"))
        r["limits"] = []
        r["history"]["days"] = 1
        r["history"]["enough_history"] = False
        lim = build(r).split("<h2>Limits</h2>", 1)[1]
        self.assertIn("Correlation, not proof.", lim)
        self.assertIn("yours go back 1 day.", lim)
        self.assertIn("Effects without a skill call are not seen.", lim)
        self.assertIn("Not enough history yet; this verdict leans on your answers.", lim)
        del r["limits"]
        self.assertIn("Correlation, not proof.", build(r))

    def test_matched_line(self):
        html = build(load())
        self.assertIn("6 prompts in 4 sessions match: spec, plan", html)
        r = load()
        r["history"].update(matched_moments=1, matched_sessions=1, keywords=["plan"])
        self.assertIn("1 prompt in 1 session matches: plan", build(r))

    def test_plurals(self):
        r = load()
        r["history"]["skills_fired"] = [{"name": "a", "count": 1, "sessions": 1, "last": ""},
                                        {"name": "b", "count": 2, "sessions": 2, "last": ""}]
        r["history"].update(sessions=1, days=1)
        html = build(r)
        self.assertIn("1 time in 1 session<", html)
        self.assertIn("2 times in 2 sessions<", html)
        self.assertNotIn("1 times", html)
        self.assertNotIn("1 sessions", html)
        self.assertIn('<span class="num">1</span><span class="lab">session</span>', html)
        self.assertIn('<span class="num">1</span><span class="lab">day of history</span>', html)


class MarkdownTests(unittest.TestCase):
    def md(self, r):
        with tempfile.TemporaryDirectory() as d:
            return page.render_md(r, Path(d) / "report.md").read_text()

    def test_no_live_images_or_links_from_text(self):
        r = load()
        r["verdict"]["reasons"] = ["see ![i](https://host/p.png?d=secret) and [x](https://host)"]
        t = self.md(r)
        self.assertNotIn("![i](", t)
        self.assertNotIn("[x](", t)

    def test_headline_verdict_reasons_limits(self):
        r = load()
        t = self.md(r)
        self.assertIn("We have spec-kit at home.", t)
        self.assertIn("The spec-kit at home: superpowers", t)
        for x in r["verdict"]["reasons"]:
            self.assertIn(x.replace("<", "\\<").replace(">", "\\>").replace("|", "\\|"), t)
        self.assertIn("Correlation, not proof.", t)
        self.assertIn("Effects without a skill call are not seen.", t)
        for h in ("You already have", "How you work", "What it would add", "Your answers", "Limits"):
            self.assertIn(h, t)

    def test_no_private_details(self):
        r = load()
        t = self.md(r)
        h = r["history"]
        for s in h["snippets"] + h["first_prompts"] + h["projects"]:
            self.assertNotIn(s, t)
        self.assertNotIn("Show details", t)

    def test_escapes(self):
        r = load()
        r["verdict"]["reasons"] = ["# big <script>alert(1)</script> a|b `x`"]
        t = self.md(r)
        self.assertNotIn("<script>", t)
        self.assertNotIn("a|b", t)
        self.assertIn("\\<script\\>", t)
        self.assertIn("a\\|b", t)
        self.assertIn("\\`x\\`", t)
        self.assertIn("\\# big", t)


if __name__ == "__main__":
    unittest.main()

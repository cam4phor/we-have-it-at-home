import json
import tempfile
import unittest
from pathlib import Path

from wehave.installed import installed_skills, read_frontmatter

FIX = Path(__file__).parent / "fixtures"


class InstalledTest(unittest.TestCase):
    def setUp(self):
        # installed_plugins.json holds absolute paths, so render a temp copy.
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        import shutil
        self.home = Path(self.tmp.name) / "home"
        shutil.copytree(FIX / "home", self.home)
        f = self.home / "plugins" / "installed_plugins.json"
        f.write_text(f.read_text().replace("__ROOT__", str(self.home)))

    def by_name(self):
        return {s["name"]: s for s in installed_skills(self.home, FIX / "proj")}

    def test_lists_user_project_and_plugin_skills(self):
        got = self.by_name()
        self.assertEqual({"alpha", "delta", "p:beta", "p:gamma"}, set(got))
        self.assertEqual("skill", got["alpha"]["kind"])
        self.assertEqual("skill", got["p:beta"]["kind"])
        self.assertEqual("command", got["p:gamma"]["kind"])
        self.assertEqual("user", got["alpha"]["source"])
        self.assertEqual("project", got["delta"]["source"])
        self.assertEqual("plugin:p", got["p:beta"]["source"])

    def test_skips_disabled_plugin(self):
        self.assertNotIn("q:off", self.by_name())

    def test_always_on_tokens(self):
        d = Path(self.tmp.name) / "h2" / "skills" / "alpha"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: alpha\ndescription: fifteen chars!!\n---\n")
        got = installed_skills(Path(self.tmp.name) / "h2", None)
        self.assertEqual(5, got[0]["always_on_tokens"])  # ceil((5 + 15) / 4)

    def test_frontmatter_multiline_description(self):
        fm = read_frontmatter(self.home / "plugins/cache/p/beta/1.0/skills/beta/SKILL.md")
        self.assertEqual("Beta does things over lines", fm["description"])

    def test_no_project_dir(self):
        self.assertNotIn("delta", {s["name"] for s in installed_skills(self.home, None)})

    def w(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_commands_and_project_enabled_plugins(self):
        proj = Path(self.tmp.name) / "proj"
        self.w(self.home / "commands/hello.md", "---\ndescription: say hi\n---\n")
        self.w(proj / ".claude/commands/pc.md", "---\ndescription: project cmd\n---\n")
        cache = Path(self.tmp.name) / "cache"
        self.w(cache / "r-user/skills/old/SKILL.md", "---\ndescription: o\n---\n")
        self.w(cache / "r-proj/skills/new/SKILL.md", "---\ndescription: n\n---\n")
        self.w(cache / "s/skills/sx/SKILL.md", "---\ndescription: s\n---\n")
        f = self.home / "plugins" / "installed_plugins.json"
        data = json.loads(f.read_text())
        data["plugins"]["r@mkt"] = [
            {"scope": "user", "installPath": str(cache / "r-user")},
            {"scope": "project", "projectPath": str(proj), "installPath": str(cache / "r-proj")}]
        data["plugins"]["s@mkt"] = [{"scope": "local", "projectPath": str(proj),
                                     "installPath": str(cache / "s")}]
        f.write_text(json.dumps(data))
        self.w(proj / ".claude/settings.json", json.dumps({"enabledPlugins": {"r@mkt": True}}))
        self.w(proj / ".claude/settings.local.json",
               json.dumps({"enabledPlugins": {"s@mkt": True, "p@mkt": False}}))
        got = {x["name"]: x for x in installed_skills(self.home, proj)}
        self.assertEqual(got["hello"]["kind"], "command")
        self.assertEqual(got["hello"]["source"], "user")
        self.assertEqual(got["hello"]["description"], "say hi")
        self.assertEqual(got["pc"]["source"], "project")
        self.assertIn("r:new", got)
        self.assertNotIn("r:old", got)
        self.assertIn("s:sx", got)
        self.assertNotIn("p:beta", got)  # turned off in settings.local.json
        self.assertIn("alpha", got)

    def test_project_that_is_home_not_listed_twice(self):
        # a project dir whose .claude is the claude home itself (working from ~)
        fake_proj = Path(self.tmp.name) / "proj-home"
        fake_proj.mkdir()
        (fake_proj / ".claude").symlink_to(self.home)
        got = [x["name"] for x in installed_skills(self.home, fake_proj)]
        self.assertEqual(sorted(got), sorted(set(got)))
        self.assertEqual(got.count("alpha"), 1)


class FrontmatterTest(unittest.TestCase):
    def fm(self, text, encoding="utf-8"):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "SKILL.md"
            f.write_bytes(text.encode(encoding))
            return read_frontmatter(f)

    def test_blank_line_inside_block_description(self):
        for style in (">", "|", ">-", "|-"):
            got = self.fm(f"---\nname: a\ndescription: {style}\n  line one\n\n  line two\nother: x\n---\n")
            self.assertEqual(got["description"], "line one line two", style)
            self.assertEqual(got["other"], "x")

    def test_bom(self):
        got = self.fm("---\nname: bommy\ndescription: d\n---\n", encoding="utf-8-sig")
        self.assertEqual(got, {"name": "bommy", "description": "d"})

    def test_missing_closing_fence_is_no_frontmatter(self):
        self.assertEqual(self.fm("---\nname: a\ndescription: d\n" + "body: line\n" * 100), {})
        self.assertEqual(self.fm("---\nname: a\n" + "k: v\n" * 70 + "---\n"), {})
        self.assertEqual(self.fm("---\nname: a\n---\n")["name"], "a")

    def test_first_line_is_capped(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "SKILL.md"
            f.write_text("x" * 5_000_000 + "\n---\nname: a\n---\n")
            from unittest import mock
            real_open = open
            sizes = []

            class Spy:
                def __init__(self, fh):
                    self.fh = fh

                def readline(self, *a):
                    sizes.append(a[0] if a else None)
                    return self.fh.readline(*a)

                def __enter__(self):
                    return self

                def __exit__(self, *e):
                    self.fh.close()
            with mock.patch("builtins.open", side_effect=lambda *a, **k: Spy(real_open(*a, **k))):
                self.assertEqual(read_frontmatter(f), {})
            self.assertTrue(sizes and all(isinstance(n, int) and n <= 1 << 20 for n in sizes), sizes)

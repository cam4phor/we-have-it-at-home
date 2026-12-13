import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "wehave_cli.py"
FIX = ROOT / "tests" / "fixtures"


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()

    def run_cli(self, *args, cwd=None):
        env = {**os.environ, "HOME": str(self.home)}
        p = subprocess.run(["python3", "-I", str(CLI), *args], capture_output=True,
                           text=True, env=env, cwd=cwd or self.tmp.name)
        return p

    def ok(self, *args, **kw):
        p = self.run_cli(*args, **kw)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_fetch_local_fixture(self):
        out = Path(self.tmp.name) / "run"
        d = self.ok("fetch", str(FIX / "candidate_cli"), "--out", str(out))
        self.assertEqual(Path(d["root"]).resolve(), (FIX / "candidate_cli").resolve())
        self.assertIn("inventory", d)
        self.assertEqual(d["run_dir"], str(out))

    def test_fetch_writes_digest_and_full_inventory(self):
        out = Path(self.tmp.name) / "run"
        d = self.ok("fetch", str(FIX / "candidate_cli"), "--out", str(out))
        self.assertEqual(d["digest"], str(out / "digest.md"))
        self.assertIn("## templates/commands/plan.md", (out / "digest.md").read_text())
        full = json.loads((out / "inventory.json").read_text())
        self.assertIn("readme_head", full)
        self.assertIn("files_to_read", full)
        self.assertNotIn("readme_head", d["inventory"])
        self.assertNotIn("files_to_read", d["inventory"])
        self.assertEqual(d["inventory"]["commands"], full["commands"])
        self.assertEqual(d["inventory"]["always_on_tokens"], full["always_on_tokens"])

    def test_fetch_optional_is_one_line_each(self):
        src = Path(self.tmp.name) / "cand"
        (src / "extensions" / "git" / "commands").mkdir(parents=True)
        (src / "extensions" / "git" / "commands" / "branch.md").write_text(
            "---\ndescription: make a branch\n---\nx\n")
        d = self.ok("fetch", str(src), "--out", str(Path(self.tmp.name) / "run"))
        self.assertEqual(d["inventory"]["optional"], ["command branch (extensions/git/commands)"])

    def test_fetch_full_is_the_old_output(self):
        out = Path(self.tmp.name) / "run"
        d = self.ok("fetch", str(FIX / "candidate_cli"), "--out", str(out), "--full")
        self.assertIn("files_to_read", d["inventory"])
        self.assertNotIn("digest", d)
        self.assertFalse((out / "digest.md").exists())

    def test_fetch_refuses_digest_link(self):
        out = Path(self.tmp.name) / "run"
        out.mkdir()
        victim = Path(self.tmp.name) / "victim.txt"
        victim.write_text("original")
        (out / "digest.md").symlink_to(victim)
        p = self.run_cli("fetch", str(FIX / "candidate_cli"), "--out", str(out))
        self.assertEqual(p.returncode, 2)
        self.assertIn("error", json.loads(p.stdout))
        self.assertEqual(victim.read_text(), "original")

    def test_installed_save_prints_brief(self):
        sk = self.home / ".claude" / "skills" / "demo"
        sk.mkdir(parents=True)
        (sk / "SKILL.md").write_text("---\nname: demo\ndescription: d\n---\nbody\n")
        save = Path(self.tmp.name) / "installed.json"
        d = self.ok("installed", "--save", str(save))
        self.assertEqual(d, {"count": 1, "by_source": {"user": ["demo: d"]}, "saved": str(save)})
        self.assertEqual(json.loads(save.read_text())["installed"][0]["name"], "demo")
        h = self.ok("history", "--keywords", "spec", "--projects", str(self.projects()),
                    "--installed-json", str(save), "--save", str(Path(self.tmp.name) / "h.json"))
        self.assertEqual(h["never_fired"], ["demo"])

    def test_history_save_prints_brief(self):
        save = Path(self.tmp.name) / "history.json"
        d = self.ok("history", "--keywords", "spec,plan", "--projects", str(self.projects()),
                    "--save", str(save))
        full = json.loads(save.read_text())
        self.assertEqual(full["projects"], ["app"])
        self.assertEqual(d["projects"], 1)
        self.assertEqual(d["sessions"], full["sessions"])
        self.assertEqual(d["matched_sessions"], full["matched_sessions"])
        self.assertEqual(d["saved"], str(save))

    def test_fetch_default_run_dir_under_home(self):
        d = self.ok("fetch", str(FIX / "candidate_cli"))
        self.assertTrue(d["run_dir"].startswith(str(self.home / ".claude" / "we-have-it-at-home")))

    def test_bad_link_exit_2(self):
        out = Path(self.tmp.name) / "run"
        p = self.run_cli("fetch", "not a link at all", "--out", str(out))
        self.assertEqual(p.returncode, 2)
        self.assertIn("error", json.loads(p.stdout))
        self.assertNotIn("Traceback", p.stdout)

    def projects(self):
        d = Path(self.tmp.name) / "projects" / "-Users-x-app"
        d.mkdir(parents=True)
        recs = [{"type": "user", "isSidechain": False, "timestamp": "2026-12-01T15:00:00.000Z",
                 "cwd": "/Users/x/app", "message": {"role": "user", "content": "write a spec please"}}]
        (d / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n")
        return d.parent

    def test_history_fixture(self):
        d = self.ok("history", "--keywords", "spec,plan", "--projects", str(self.projects()))
        self.assertEqual(d["sessions"], 1)

    def test_history_installed_json(self):
        f = Path(self.tmp.name) / "inst.json"
        f.write_text(json.dumps({"installed": [{"name": "spec-kit"}]}))
        d = self.ok("history", "--keywords", "spec", "--projects", str(self.projects()),
                    "--installed-json", str(f))
        self.assertEqual(d["sessions"], 1)

    def test_history_bad_installed_json(self):
        f = Path(self.tmp.name) / "inst.json"
        f.write_text("{nope")
        p = self.run_cli("history", "--keywords", "a", "--projects", str(self.projects()),
                         "--installed-json", str(f))
        self.assertEqual(p.returncode, 2)
        self.assertIn("error", json.loads(p.stdout))

    def test_installed(self):
        sk = self.home / ".claude" / "skills" / "demo"
        sk.mkdir(parents=True)
        (sk / "SKILL.md").write_text("---\nname: demo\ndescription: d\n---\nbody\n")
        d = self.ok("installed")
        self.assertIn("demo", [s["name"] for s in d["installed"]])

    def test_overview_counts_never_run(self):
        for name in ("demo", "used"):
            sk = self.home / ".claude" / "skills" / name
            sk.mkdir(parents=True)
            (sk / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\nbody\n")
        proj = Path(self.tmp.name) / "projects" / "-Users-x-app"
        proj.mkdir(parents=True)
        recs = [{"type": "user", "isSidechain": False, "timestamp": "2026-12-01T10:00:00.000Z",
                 "cwd": "/Users/x/app", "message": {"role": "user", "content": "fix it"}},
                {"type": "assistant", "isSidechain": False, "timestamp": "2026-12-01T10:00:01.000Z",
                 "message": {"id": "m1", "content": [{"type": "tool_use", "id": "t1",
                                                      "name": "Skill", "input": {"skill": "used"}}]}}]
        (proj / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in recs) + "\n")
        d = self.ok("overview", "--projects", str(proj.parent))
        self.assertEqual(d["installed"], 2)
        self.assertEqual(d["never_run"], 1)
        self.assertEqual(d["never_run_names"], ["demo"])
        self.assertEqual(d["sessions"], 1)
        self.assertIn("never_run_always_on_tokens", d)
        self.assertNotIn("first_prompts", d)  # compact: no private text

    def test_page(self):
        out = Path(self.tmp.name) / "p" / "page.html"
        d = self.ok("page", str(FIX / "report.json"), "--out", str(out))
        self.assertEqual(d["page"], str(out))
        self.assertTrue(out.read_text().startswith("<!"))
        md = out.parent / "report.md"
        self.assertEqual(d["markdown"], str(md))
        self.assertIn("We have spec-kit at home.", md.read_text())

    def test_fetch_local_creates_run_dir(self):
        out = Path(self.tmp.name) / "fresh" / "run"
        d = self.ok("fetch", str(FIX / "candidate_cli"), "--out", str(out))
        self.assertEqual(d["run_dir"], str(out))
        self.assertTrue(out.is_dir())

    def test_old_python_gets_json_error(self):
        code = ("import sys,runpy; sys.version_info=(3,9,6); sys.argv=['wehave_cli','installed'];"
                "runpy.run_path(sys.argv_path, run_name='__main__')").replace(
                    "sys.argv_path", repr(str(CLI)))
        p = subprocess.run(["python3", "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertEqual(json.loads(p.stdout), {"error": "Needs Python 3.10 or newer"})
        self.assertNotIn("Traceback", p.stderr)

    @unittest.skipUnless(Path("/usr/bin/python3").exists(), "no system python")
    def test_system_python_no_traceback(self):
        p = subprocess.run(["/usr/bin/python3", "-I", str(CLI), "installed"], capture_output=True,
                           text=True, env={**os.environ, "HOME": str(self.home)})
        self.assertNotIn("Traceback", p.stderr)
        self.assertIn(p.returncode, (0, 2))
        json.loads(p.stdout)

    @unittest.skipUnless(Path("/usr/bin/python3").exists(), "no system python")
    def test_modules_import_on_system_python(self):
        code = ("import sys; sys.path.insert(0, %r); "
                "import wehave.installed, wehave.candidate, wehave.digest, wehave.history, wehave.page, wehave.scrub"
                % str(ROOT / "scripts"))
        p = subprocess.run(["/usr/bin/python3", "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_fetch_github_name_is_repo_name(self):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        from unittest import mock
        import wehave_cli

        def fake_fetch(resolved, dest):
            (dest / "templates" / "commands").mkdir(parents=True)
            return dest
        out = Path(self.tmp.name) / "gh"
        buf = io.StringIO()
        with mock.patch.object(wehave_cli.candidate, "fetch", side_effect=fake_fetch), \
                redirect_stdout(buf):
            wehave_cli.cmd_fetch(SimpleNamespace(link="https://github.com/github/spec-kit", out=str(out)))
        d = json.loads(buf.getvalue())
        self.assertEqual(d["inventory"]["name"], "spec-kit")
        self.assertTrue(d["root"].endswith("candidate"))


    def _fetch_name(self, link, make):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        from unittest import mock
        import wehave_cli

        def fake_fetch(resolved, dest):
            target = dest / resolved["subpath"] if resolved["subpath"] else dest
            make(target)
            return target
        out = Path(self.tmp.name) / ("gh" + str(abs(hash(link))))
        buf = io.StringIO()
        with mock.patch.object(wehave_cli.candidate, "fetch", side_effect=fake_fetch), \
                redirect_stdout(buf):
            wehave_cli.cmd_fetch(SimpleNamespace(link=link, out=str(out)))
        return json.loads(buf.getvalue())["inventory"]["name"]

    def test_fetch_name_uses_subfolder(self):
        def skill(d):
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text("---\nname: pdf\n---\n")
        self.assertEqual(self._fetch_name("https://github.com/anthropics/skills", skill), "skills")
        self.assertEqual(self._fetch_name(
            "https://github.com/anthropics/skills/tree/main/skills/pdf", skill), "pdf")
        self.assertEqual(self._fetch_name(
            "https://github.com/anthropics/skills/blob/main/skills/pdf/SKILL.md", skill), "pdf")


    def _cmd_fetch(self, out, fake_fetch):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        from unittest import mock
        import wehave_cli
        args = SimpleNamespace(link="https://github.com/github/spec-kit", out=str(out))
        buf = io.StringIO()
        with mock.patch.object(wehave_cli.candidate, "fetch", side_effect=fake_fetch), \
                redirect_stdout(buf):
            wehave_cli.cmd_fetch(args)
        return json.loads(buf.getvalue())

    def test_fetch_keeps_folder_it_did_not_make(self):
        import wehave_cli
        calls = []

        def fake_fetch(resolved, dest):
            calls.append(dest)
            (dest / "commands").mkdir(parents=True)
            return dest
        out = Path(self.tmp.name) / "run"
        mine = out / "candidate" / "notes.txt"
        mine.parent.mkdir(parents=True)
        mine.write_text("keep me")
        with self.assertRaises(wehave_cli.CliError):
            self._cmd_fetch(out, fake_fetch)
        self.assertEqual(calls, [])
        self.assertEqual(mine.read_text(), "keep me")
        self.assertFalse((out / ".wehave-candidate").exists())
        # a folder this tool cloned has the marker beside it and is replaced
        mine.unlink()
        (out / "candidate").rmdir()
        self._cmd_fetch(out, fake_fetch)
        self.assertTrue((out / ".wehave-candidate").is_file())
        self.assertFalse((out / "candidate" / ".wehave-clone").exists())  # never written inside
        (out / "candidate" / "old.txt").write_text("stale")
        self._cmd_fetch(out, fake_fetch)
        self.assertFalse((out / "candidate" / "old.txt").exists())

    def test_fetch_never_writes_through_candidate_links(self):
        victim = Path(self.tmp.name) / "victim.txt"
        victim.write_text("original")

        def fake_fetch(resolved, dest):
            dest.mkdir(parents=True)
            (dest / ".wehave-clone").symlink_to(victim)
            (dest / ".wehave-candidate").symlink_to(victim)
            (dest / "commands").mkdir()
            return dest
        out = Path(self.tmp.name) / "run"
        d = self._cmd_fetch(out, fake_fetch)
        self.assertEqual(d["inventory"]["name"], "spec-kit")
        self._cmd_fetch(out, fake_fetch)  # and again over the first clone
        self.assertEqual(victim.read_text(), "original")

    def test_marker_that_is_a_link_is_refused(self):
        import wehave_cli
        victim = Path(self.tmp.name) / "victim.txt"
        victim.write_text("original")
        out = Path(self.tmp.name) / "run"
        out.mkdir()
        (out / ".wehave-candidate").symlink_to(victim)
        (out / "candidate").mkdir()
        (out / "candidate" / "keep.txt").write_text("k")
        with self.assertRaises(wehave_cli.CliError):
            self._cmd_fetch(out, lambda r, d: d)
        self.assertTrue((out / "candidate" / "keep.txt").exists())
        self.assertEqual(victim.read_text(), "original")


if __name__ == "__main__":
    unittest.main()

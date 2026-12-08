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

    def test_page(self):
        out = Path(self.tmp.name) / "p" / "page.html"
        d = self.ok("page", str(FIX / "report.json"), "--out", str(out))
        self.assertEqual(d["page"], str(out))
        self.assertTrue(out.read_text().startswith("<!"))


if __name__ == "__main__":
    unittest.main()

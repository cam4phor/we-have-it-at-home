import subprocess
import tempfile
from unittest import mock
import unittest
from pathlib import Path

from wehave import candidate

FIX = Path(__file__).parent / "fixtures"


class CandidateTests(unittest.TestCase):
    def test_resolve_forms(self):
        r = candidate.resolve_link("https://github.com/github/spec-kit")
        self.assertEqual(r["kind"], "github")
        self.assertEqual(r["clone_url"], "https://github.com/github/spec-kit.git")
        self.assertIsNone(r["ref"])
        self.assertEqual(r["subpath"], "")
        self.assertEqual(r["name"], "spec-kit")
        self.assertEqual(candidate.resolve_link("github/spec-kit")["clone_url"],
                         "https://github.com/github/spec-kit.git")
        t = candidate.resolve_link("https://github.com/github/spec-kit/tree/main/templates")
        self.assertEqual((t["ref"], t["subpath"]), ("main", "templates"))
        b = candidate.resolve_link(
            "https://github.com/github/spec-kit/blob/main/templates/commands/plan.md")
        self.assertEqual((b["ref"], b["subpath"]), ("main", "templates/commands"))
        loc = candidate.resolve_link(str(FIX / "candidate_cli"))
        self.assertEqual(loc["kind"], "local")
        with self.assertRaises(ValueError) as cm:
            candidate.resolve_link("spec-kit")
        self.assertEqual(str(cm.exception), "Paste a GitHub link or a local folder")

    def test_fetch_local_returns_path(self):
        root = FIX / "candidate_cli"
        r = candidate.resolve_link(str(root))
        self.assertEqual(candidate.fetch(r, Path(tempfile.gettempdir()) / "nope"), root)

    def test_inventory_cli_repo(self):
        inv = candidate.inventory(FIX / "candidate_cli")
        self.assertIn("plan", [c["name"] for c in inv["commands"]])
        self.assertEqual(inv["commands"][0]["description"], "Create an implementation plan")
        self.assertIn("scripts/bash/setup.sh", inv["scripts"])
        self.assertTrue(any("specify" in s for s in inv["install_steps"]))
        self.assertTrue(any("uv tool install" in s for s in inv["install_steps"]))
        self.assertEqual(inv["skills"], [])
        self.assertIn("scripts/bash/setup.sh", inv["files_to_read"])
        self.assertIn("templates/commands/plan.md", inv["files_to_read"])
        self.assertIn("Spec Kit", inv["readme_head"])

    def test_inventory_plugin(self):
        inv = candidate.inventory(FIX / "candidate_plugin")
        self.assertEqual([s["name"] for s in inv["skills"]], ["x"])
        self.assertEqual(inv["hooks"], ["hooks/hooks.json"])
        self.assertEqual(sorted(inv["mcp_servers"]), ["alpha", "beta"])
        self.assertGreater(inv["always_on_tokens"], 0)

    def test_resolve_rejects_traversal(self):
        with self.assertRaises(ValueError):
            candidate.resolve_link("https://github.com/a/b/tree/main/../../..")

    def test_fetch_errors_are_friendly(self):
        r = candidate.resolve_link("https://github.com/a/b/tree/main/nope")
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "c"
            with mock.patch("subprocess.run", side_effect=subprocess.CalledProcessError(128, "git")):
                with self.assertRaisesRegex(ValueError, "Couldn't download"):
                    candidate.fetch(r, dest)
            with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("git", 120)):
                with self.assertRaisesRegex(ValueError, "Couldn't download"):
                    candidate.fetch(r, dest)

            def fake(*a, **k):
                dest.mkdir()
            with mock.patch("subprocess.run", side_effect=fake):
                with self.assertRaisesRegex(ValueError, "isn't in the repo"):
                    candidate.fetch(r, dest)
            dest2 = Path(td) / "d"
            bad = dict(r, subpath="../..")
            with mock.patch("subprocess.run", side_effect=lambda *a, **k: dest2.mkdir()):
                with self.assertRaises(ValueError):
                    candidate.fetch(bad, dest2)

    def test_files_to_read_priority_and_commands_counted(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "skills/big").mkdir(parents=True)
            (root / "skills/big/SKILL.md").write_text("---\nname: big\ndescription: abcd\n---\n" + "x" * 5000)
            (root / "commands").mkdir()
            (root / "commands/cmd.md").write_text("---\ndescription: efgh\n---\n" + "y" * 5000)
            (root / "scripts").mkdir()
            for i in range(40):
                (root / f"scripts/s{i}.sh").write_text("echo")
            inv = candidate.inventory(root)
            self.assertEqual(len(inv["files_to_read"]), 30)
            self.assertEqual(inv["files_to_read"][0], "skills/big/SKILL.md")
            self.assertEqual(inv["files_to_read"][1], "commands/cmd.md")
            self.assertEqual(inv["always_on_tokens"], -(-(len("big") + 4 + len("cmd") + 4) // 4))

    def test_shallow_beats_deep_within_tier(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "templates/commands").mkdir(parents=True)
            (root / "templates/commands/big.md").write_text("z" * 9000)
            for i in range(35):
                d = root / f"presets/p{i}/commands"
                d.mkdir(parents=True)
                (d / "small.md").write_text("a")
            files = candidate.inventory(root)["files_to_read"]
            self.assertEqual(files[0], "templates/commands/big.md")


if __name__ == "__main__":
    unittest.main()

import tempfile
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


if __name__ == "__main__":
    unittest.main()

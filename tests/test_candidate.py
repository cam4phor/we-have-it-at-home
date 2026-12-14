import json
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

    def test_resolve_strips_query_fragment_and_slash(self):
        for link in ("https://github.com/github/spec-kit?tab=readme-ov-file",
                     "https://github.com/github/spec-kit#readme",
                     "https://github.com/github/spec-kit/",
                     "https://github.com/github/spec-kit/?tab=readme-ov-file#readme"):
            r = candidate.resolve_link(link)
            self.assertEqual(r["clone_url"], "https://github.com/github/spec-kit.git", link)
            self.assertEqual((r["name"], r["subpath"], r["ref"]), ("spec-kit", "", None), link)
        t = candidate.resolve_link("https://github.com/github/spec-kit/tree/main/templates/?x=1#y")
        self.assertEqual((t["ref"], t["subpath"]), ("main", "templates"))

    def _speckit(self, root):
        def w(rel, text="x"):
            f = root / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        w(".github/skills/maint/SKILL.md", "---\nname: maint\ndescription: repo upkeep\n---\n")
        w(".github/scripts/check.py")
        w("tests/commands/fake.md", "---\ndescription: test only\n---\n")
        w("docs/commands/doc.md", "---\ndescription: doc only\n---\n")
        w("templates/commands/plan.md", "---\ndescription: Create a plan\n---\n")
        w("templates/commands/tasks.md", "---\ndescription: Make tasks\n---\n")
        w("presets/lean/commands/plan.md", "---\ndescription: Lean plan variant here\n---\n")
        w("extensions/git/commands/commit.md", "---\ndescription: Commit\n---\n")
        w("extensions/git/scripts/bash/auto-commit.sh")
        w("scripts/bash/create-new-feature.sh")
        w("scripts/powershell/create-new-feature.ps1")
        w("scripts/python/create_new_feature.py")
        w("scripts/bash/setup-plan.sh")
        w("scripts/powershell/setup-plan.ps1")
        w("README.md", "# Kit\n\nRun these commands to install it.\n\n"
                       "| Install a bundle | [Bundle](https://x.example/install) |\n"
                       "- [Installation](https://x.example/installation.html)\n\n"
                       "```bash\nuv tool install kit-cli\nkit init demo\n```\n\n"
                       "npx kit-install now\n")

    def test_inventory_speckit_shaped(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._speckit(root)
            inv = candidate.inventory(root)
            self.assertEqual(inv["skills"], [])
            self.assertEqual(sorted(c["path"] for c in inv["commands"]),
                             ["templates/commands/plan.md", "templates/commands/tasks.md"])
            self.assertEqual(sorted((o["kind"], o["path"]) for o in inv["optional"]), [
                ("command", "extensions/git/commands/commit.md"),
                ("command", "presets/lean/commands/plan.md"),
                ("script", "extensions/git/scripts/bash/auto-commit.sh")])
            for o in inv["optional"]:
                self.assertEqual(set(o) >= {"name", "description", "path"}, True)
            self.assertEqual(inv["scripts"], ["scripts/bash/create-new-feature.sh",
                                              "scripts/bash/setup-plan.sh"])
            self.assertEqual(inv["script_variants"]["scripts/bash/create-new-feature.sh"], [
                "scripts/bash/create-new-feature.sh", "scripts/powershell/create-new-feature.ps1",
                "scripts/python/create_new_feature.py"])
            self.assertEqual(inv["install_steps"], ["uv tool install kit-cli", "npx kit-install now"])
            self.assertEqual(inv["always_on_tokens"],
                             -(-(len("plan") + len("Create a plan") + len("tasks") + len("Make tasks")) // 4))
            self.assertIn("scripts/bash/create-new-feature.sh", inv["files_to_read"])
            self.assertNotIn("scripts/powershell/create-new-feature.ps1", inv["files_to_read"])
            for f in inv["files_to_read"]:
                self.assertFalse(f.startswith((".github", "tests/", "docs/", "presets/", "extensions/")), f)

    def test_skill_folder_named_docs_is_kept(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "skills/docs").mkdir(parents=True)
            (root / "skills/docs/SKILL.md").write_text("---\nname: docs\ndescription: d\n---\n")
            self.assertEqual([s["name"] for s in candidate.inventory(root)["skills"]], ["docs"])

    def test_plugin_json_inline_hooks_and_mcp(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".claude-plugin").mkdir()
            (root / ".claude-plugin/plugin.json").write_text(json.dumps({
                "name": "p",
                "hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "x"}]}]},
                "mcpServers": {"gamma": {"command": "g"}}}))
            inv = candidate.inventory(root)
            self.assertEqual(inv["hooks"], [".claude-plugin/plugin.json"])
            self.assertEqual(inv["mcp_servers"], ["gamma"])
            self.assertEqual(inv["files_to_read"][0], ".claude-plugin/plugin.json")

    def test_plugin_json_hook_and_mcp_paths(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".claude-plugin").mkdir()
            (root / "cfg").mkdir()
            (root / "cfg/my-hooks.json").write_text("{}")
            (root / "cfg/servers.json").write_text(json.dumps({"mcpServers": {"delta": {}}}))
            (root / ".claude-plugin/plugin.json").write_text(json.dumps({
                "hooks": "./cfg/my-hooks.json", "mcpServers": "./cfg/servers.json"}))
            inv = candidate.inventory(root)
            self.assertEqual(inv["hooks"], ["cfg/my-hooks.json"])
            self.assertEqual(inv["mcp_servers"], ["delta"])
            self.assertIn("cfg/my-hooks.json", inv["files_to_read"])

    def test_plugin_fixture_lists_plugin_json(self):
        inv = candidate.inventory(FIX / "candidate_plugin")
        self.assertIn(".claude-plugin/plugin.json", inv["files_to_read"])


    def test_dot_claude_folders_are_walked(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for rel, text in ((".claude/skills/foo/SKILL.md", "---\nname: foo\ndescription: f\n---\n"),
                              (".claude/commands/bar.md", "---\ndescription: b\n---\n"),
                              (".claude-plugin/commands/baz.md", "---\ndescription: z\n---\n"),
                              (".github/skills/maint/SKILL.md", "---\nname: maint\n---\n"),
                              (".vscode/commands/v.md", "x"),
                              (".devcontainer/scripts/d.sh", "x"),
                              (".other/commands/o.md", "x")):
                f = root / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(text)
            inv = candidate.inventory(root)
            self.assertEqual([s["name"] for s in inv["skills"]], ["foo"])
            self.assertEqual(sorted(c["path"] for c in inv["commands"]),
                             [".claude-plugin/commands/baz.md", ".claude/commands/bar.md"])
            self.assertEqual(inv["scripts"], [])


    def tree(self, root, files):
        for rel, text in files.items():
            f = root / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)

    # M9
    def test_resolve_github_case_insensitive(self):
        r = candidate.resolve_link("HTTPS://GitHub.com/Owner/Repo/Tree/main/x")
        self.assertEqual((r["kind"], r["ref"], r["subpath"]), ("github", "main", "x"))

    def test_slash_ref_retries_longer_ref(self):
        r = candidate.resolve_link("https://github.com/o/r/tree/feature/foo/skills/x")
        self.assertEqual((r["ref"], r["subpath"]), ("feature", "foo/skills/x"))
        calls = []
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "c"

            def fake(cmd, **kw):
                calls.append(cmd)
                ref = cmd[cmd.index("--branch") + 1]
                if ref != "feature/foo":
                    raise subprocess.CalledProcessError(128, "git")
                (dest / "skills/x").mkdir(parents=True)
            with mock.patch("subprocess.run", side_effect=fake):
                got = candidate.fetch(r, dest)
            self.assertEqual(got, (dest / "skills/x").resolve())
            self.assertEqual([c[c.index("--branch") + 1] for c in calls], ["feature", "feature/foo"])
            for c in calls:
                self.assertEqual(c[0], "git")
                self.assertEqual(c[1:1 + len(candidate._GIT_SAFE)], candidate._GIT_SAFE)
                self.assertEqual(c[1 + len(candidate._GIT_SAFE)], "clone")

    def test_long_description_is_capped(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "SKILL.md"
            p.write_text("---\nname: s\ndescription: " + "a" * 5000 + "\n---\n")
            self.assertLessEqual(len(candidate._entry("s", "SKILL.md", p)["description"]), candidate._DESC_MAX + 2)

    def test_git_runs_with_links_hooks_and_file_remotes_off(self):
        seen = []
        with mock.patch("subprocess.run", side_effect=lambda cmd, **kw: seen.append(cmd)):
            candidate._git(["git", "clone", "u", "d"])
        cmd = " ".join(seen[0])
        for flag in ("core.symlinks=false", "core.hooksPath=/dev/null", "protocol.file.allow=never"):
            self.assertIn("-c " + flag, cmd)

    def test_slash_ref_gives_up_after_three_segments(self):
        r = candidate.resolve_link("https://github.com/o/r/tree/a/b/c/d/e")
        calls = []

        def fake(cmd, **kw):
            calls.append(cmd[cmd.index("--branch") + 1])
            raise subprocess.CalledProcessError(128, "git")
        with tempfile.TemporaryDirectory() as td, mock.patch("subprocess.run", side_effect=fake):
            with self.assertRaisesRegex(ValueError, "Couldn't download"):
                candidate.fetch(r, Path(td) / "c")
        self.assertEqual(calls, ["a", "a/b", "a/b/c"])

    def test_blob_slash_ref_keeps_file_segment(self):
        r = candidate.resolve_link("https://github.com/o/r/blob/feat/x/SKILL.md")
        self.assertEqual((r["ref"], r["subpath"]), ("feat", "x"))
        self.assertEqual(r["alternates"], [["feat/x", ""]])  # never a split that eats the file

    def test_commit_sha_fetched_then_checked_out(self):
        sha = "0123456789abcdef0123456789abcdef01234567"
        r = candidate.resolve_link(f"https://github.com/o/r/tree/{sha}/skills/x")
        calls = []
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "c"

            def fake(cmd, **kw):
                calls.append(cmd)
                if "checkout" in cmd:
                    (dest / "skills/x").mkdir(parents=True)
            with mock.patch("subprocess.run", side_effect=fake):
                candidate.fetch(r, dest)
        net = [c for c in calls if "fetch" in c or "clone" in c]
        self.assertEqual(len(net), 1)
        self.assertIn("--depth", net[0])
        self.assertIn(sha, net[0])
        self.assertIn("--no-recurse-submodules", net[0])
        self.assertTrue(any("checkout" in c and "FETCH_HEAD" in c for c in calls))
        self.assertFalse(any("clone" in c for c in calls))

    # M10
    def test_pyproject_scripts_without_tomllib(self):
        with mock.patch.object(candidate, "tomllib", None):
            inv = candidate.inventory(FIX / "candidate_cli")
        self.assertTrue(any(s.startswith("pyproject script: specify") for s in inv["install_steps"]),
                        inv["install_steps"])
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.tree(root, {"pyproject.toml": '[project]\nname = "x"\n\n[project.scripts]\n'
                                               'tool-a = "pkg.cli:main"\n# c\ntool_b = \'pkg:b\'\n'
                                               '\n[tool.other]\nnope = "x"\n'})
            with mock.patch.object(candidate, "tomllib", None):
                steps = candidate.inventory(root)["install_steps"]
            self.assertEqual(steps, ["pyproject script: tool-a -> pkg.cli:main",
                                     "pyproject script: tool_b -> pkg:b"])

    # M11
    def test_symlinked_manifests_not_followed(self):
        with tempfile.TemporaryDirectory() as td:
            outside = Path(td) / "outside"
            root = Path(td) / "repo"
            self.tree(outside, {"pyproject.toml": '[project.scripts]\nevil = "x:y"\n',
                                "package.json": '{"bin": {"evil": "x.js"}}'})
            root.mkdir()
            (root / "pyproject.toml").symlink_to(outside / "pyproject.toml")
            (root / "package.json").symlink_to(outside / "package.json")
            self.assertEqual(candidate.inventory(root)["install_steps"], [])

    # M12
    def test_git_missing_and_outside_errors(self):
        r = candidate.resolve_link("https://github.com/a/b")
        with tempfile.TemporaryDirectory() as td:
            with mock.patch("subprocess.run", side_effect=FileNotFoundError("git")):
                with self.assertRaisesRegex(ValueError, "^git is not installed"):
                    candidate.fetch(r, Path(td) / "c")
            dest = Path(td) / "d"
            bad = dict(r, subpath="../..")
            with mock.patch("subprocess.run", side_effect=lambda *a, **k: dest.mkdir()):
                with self.assertRaisesRegex(ValueError, "^That link points outside the repo"):
                    candidate.fetch(bad, dest)
        with self.assertRaisesRegex(ValueError, "^That link points outside the repo"):
            candidate.resolve_link("https://github.com/a/b/tree/main/../../..")

    # M13
    def test_install_name_rule_only_near_top(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.tree(root, {"install.sh": "x", "tools/setup.py": "x",
                             "src/pkg/sub/installer.py": "x", "src/pkg/setup_utils.py": "x",
                             "scripts/deep/er/install.sh": "x"})
            inv = candidate.inventory(root)
            self.assertEqual(inv["scripts"], ["install.sh", "scripts/deep/er/install.sh", "tools/setup.py"])

    # M14
    def test_language_trees_not_grouped(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.tree(root, {"scripts/python/build.py": "x", "scripts/js/build.js": "x",
                             "scripts/a/bash/run.sh": "x", "scripts/b/powershell/run.ps1": "x",
                             "scripts/bash/go.sh": "x", "scripts/pwsh/go.ps1": "x",
                             "scripts/python/go.py": "x"})
            inv = candidate.inventory(root)
            self.assertEqual(inv["scripts"], ["scripts/a/bash/run.sh", "scripts/b/powershell/run.ps1",
                                              "scripts/bash/go.sh", "scripts/js/build.js",
                                              "scripts/python/build.py"])
            self.assertEqual(inv["script_variants"]["scripts/bash/go.sh"],
                             ["scripts/bash/go.sh", "scripts/pwsh/go.ps1", "scripts/python/go.py"])

    # M15
    def test_mcp_path_file_odd_shapes(self):
        for body, want in (({"mcpServers": []}, []), ({"mcpServers": "x"}, []), ([1, 2], []),
                           ({"srv": {"command": "s"}, "note": "x"}, ["srv"])):
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                self.tree(root, {"m.json": json.dumps(body),
                                 ".claude-plugin/plugin.json": json.dumps({"mcpServers": "./m.json"})})
                self.assertEqual(candidate.inventory(root)["mcp_servers"], want, body)

    # M16
    def test_settings_hooks_and_plugin_custom_paths(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.tree(root, {
                ".claude/settings.json": json.dumps({"hooks": {"Stop": [{"hooks": []}]}}),
                "sub/.claude/settings.local.json": json.dumps({"permissions": {}}),
                ".claude-plugin/plugin.json": json.dumps({
                    "commands": ["./custom/special.md", "./more"], "skills": "./my-skills"}),
                "custom/special.md": "---\ndescription: sp\n---\n",
                "more/a.md": "---\ndescription: aa\n---\n",
                "my-skills/s1/SKILL.md": "---\nname: s1\ndescription: one\n---\n"})
            inv = candidate.inventory(root)
            self.assertEqual(inv["hooks"], [".claude/settings.json"])
            self.assertEqual(sorted(c["name"] for c in inv["commands"]), ["a", "special"])
            self.assertEqual([s["name"] for s in inv["skills"]], ["s1"])
            self.assertIn("custom/special.md", inv["files_to_read"])
            self.assertIn("my-skills/s1/SKILL.md", inv["files_to_read"])
            # paths pointing outside the repo add nothing
            (root / ".claude-plugin/plugin.json").write_text(json.dumps({"commands": "../../etc"}))
            self.assertEqual(candidate.inventory(root)["commands"], [])

    def test_ref_starting_with_dash_rejected(self):
        for link in ("https://github.com/o/r/tree/-x/skills", "https://github.com/o/r/tree/--upload-pack=x"):
            with self.assertRaises(ValueError) as cm:
                candidate.resolve_link(link)
            self.assertEqual(str(cm.exception), "Paste a GitHub link or a local folder")

    def test_uppercase_sha_lowercased(self):
        sha = "0123456789ABCDEF0123456789ABCDEF01234567"
        r = candidate.resolve_link(f"https://github.com/o/r/tree/{sha}")
        self.assertEqual(r["ref"], sha.lower())
        calls = []
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "c"
            with mock.patch("subprocess.run", side_effect=lambda cmd, **k: calls.append(cmd)):
                candidate.fetch(r, dest)
        self.assertTrue(any("fetch" in c and sha.lower() in c for c in calls))

    def test_no_retry_after_timeout(self):
        r = candidate.resolve_link("https://github.com/o/r/tree/feature/foo/x")
        calls = []

        def fake(cmd, **kw):
            calls.append(cmd)
            raise subprocess.TimeoutExpired("git", 120)
        with tempfile.TemporaryDirectory() as td, mock.patch("subprocess.run", side_effect=fake):
            with self.assertRaisesRegex(ValueError, "Couldn't download"):
                candidate.fetch(r, Path(td) / "c")
        self.assertEqual(len(calls), 1)

if __name__ == "__main__":
    unittest.main()

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from wehave.history import summarize

NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)


def user(text, ts="2026-12-01T15:00:00.000Z", cwd="/Users/x/app", **extra):
    rec = {"type": "user", "isSidechain": False, "timestamp": ts, "cwd": cwd,
           "message": {"role": "user", "content": text}}
    rec.update(extra)
    return rec


def skill_call(name, tool_id, msg_id="msg_1", ts="2026-12-01T15:00:01.000Z"):
    return {"type": "assistant", "isSidechain": False, "timestamp": ts,
            "message": {"id": msg_id, "content": [
                {"type": "tool_use", "id": tool_id, "name": "Skill",
                 "input": {"skill": name}}]}}


def tool_call(name, tool_id, msg_id):
    return {"type": "assistant", "isSidechain": False,
            "timestamp": "2026-12-01T15:00:02.000Z",
            "message": {"id": msg_id, "content": [
                {"type": "tool_use", "id": tool_id, "name": name, "input": {}}]}}


def agent_call(tool, subagent, tool_id, sidechain=False, ts="2026-12-03T09:00:00.000Z"):
    return {"type": "assistant", "isSidechain": sidechain, "timestamp": ts,
            "message": {"id": "m" + tool_id, "content": [
                {"type": "tool_use", "id": tool_id, "name": tool,
                 "input": {"subagent_type": subagent, "prompt": "do it"}}]}}


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.proj = self.root / "-Users-x-app"
        self.proj.mkdir()

    def write(self, rel, records, raw_lines=()):
        p = self.root / "-Users-x-app" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        lines = [r if isinstance(r, str) else json.dumps(r, separators=(",", ":"))
                 for r in records]
        p.write_text("\n".join(list(lines) + list(raw_lines)) + "\n")

    def run_summary(self, kw=(), installed=()):
        return summarize(self.root, list(kw), list(installed), NOW)

    def test_counts_sessions_ignores_subagents(self):
        self.write("s1.jsonl", [user("hello there", ts="2026-11-01T10:00:00.000Z")])
        self.write("s2.jsonl", [user("again", ts="2026-12-01T10:00:00.000Z")])
        self.write("s1/subagents/a.jsonl", [user("sub prompt")])
        s = self.run_summary()
        self.assertEqual(s["sessions"], 2)
        self.assertEqual(s["first"], "2026-11-01")
        self.assertEqual(s["last"], "2026-12-01")
        self.assertEqual(s["days"], 38)  # 2026-11-01 up to NOW (2026-12-08)
        self.assertEqual(s["projects"], ["app"])
        self.assertNotIn("sub prompt", s["first_prompts"])

    def test_file_with_no_prompt_is_not_a_session(self):
        # Claude Code leaves stub logs (opened, resumed or bridged, nothing typed).
        self.write("s1.jsonl", [user("real work", ts="2026-12-01T10:00:00.000Z")])
        self.write("stub.jsonl", [
            {"type": "last-prompt", "leafUuid": "u1"},
            {"type": "permission-mode"},
            {"type": "attachment", "isSidechain": False,
             "timestamp": "2026-12-02T10:00:00.000Z"}])
        self.write("wrappers.jsonl", [
            user("<command-name>/clear</command-name>", ts="2026-12-03T10:00:00.000Z")])
        self.write("empty.jsonl", [])
        s = self.run_summary()
        self.assertEqual(s["sessions"], 1)
        self.assertEqual(s["first"], "2026-12-01")
        self.assertEqual(s["last"], "2026-12-01")

    def test_skills_fired_and_never_fired(self):
        self.write("s1.jsonl", [
            skill_call("superpowers:brainstorming", "t1", "m1"),
            skill_call("superpowers:brainstorming", "t1", "m1"),  # same id: once
            skill_call("superpowers:brainstorming", "t2", "m2"),
            tool_call("Bash", "t3", "m3"),
        ])
        self.write("s2.jsonl", [skill_call("alpha", "t4", "m4")])
        s = self.run_summary(installed=["alpha", "brainstorming", "gamma", "other:delta"])
        fired = {f["name"]: f for f in s["skills_fired"]}
        self.assertEqual(fired["superpowers:brainstorming"]["count"], 2)
        self.assertEqual(fired["superpowers:brainstorming"]["sessions"], 1)
        self.assertEqual(fired["alpha"]["sessions"], 1)
        self.assertEqual(s["skills_fired"][0]["name"], "superpowers:brainstorming")
        self.assertEqual(s["never_fired"], ["gamma", "other:delta"])
        self.assertIn(["Bash", 1], s["tool_mix"])

    def test_wrapper_prompts_are_not_prompts(self):
        self.write("s1.jsonl", [
            user("<command-name>/foo</command-name>"),
            user("meta stuff", isMeta=True),
            user("This session is being continued from x"),
            user("Caveat: blah"),
            {"type": "user", "isSidechain": True, "timestamp": "2026-12-01T15:00:00.000Z",
             "message": {"content": "sidechain words"}},
            {"type": "user", "timestamp": "2026-12-01T15:00:00.000Z",
             "message": {"content": [{"type": "tool_result", "tool_use_id": "a",
                                      "content": "result words"}]}},
            user([{"type": "text", "text": "real list prompt"}, {"type": "image"}]),
            user("real prompt"),
        ])
        s = self.run_summary()
        self.assertEqual(s["first_prompts"], ["real list prompt", "real prompt"])

    def test_corrections_and_near_skill(self):
        self.write("s1.jsonl", [
            user("start"),
            skill_call("superpowers:brainstorming", "t1"),
            user("no, that's wrong"),
            user("fine"),
            user("ok"),
            user("later"),
            user("nope"),  # beyond 3 prompts after the skill call
        ])
        s = self.run_summary()
        self.assertEqual(s["corrections"]["total"], 2)
        self.assertEqual(s["corrections"]["near_skill"],
                         {"superpowers:brainstorming": 1})

    def test_interrupt_counts_as_correction(self):
        self.write("s1.jsonl", [
            skill_call("alpha", "t1"),
            {"type": "user", "isSidechain": False, "timestamp": "2026-12-01T15:00:00.000Z",
             "message": {"content": [{"type": "text",
                                      "text": "[Request interrupted by user for tool use]"}]}},
        ])
        s = self.run_summary()
        self.assertEqual(s["corrections"]["total"], 1)
        self.assertEqual(s["corrections"]["near_skill"], {"alpha": 1})
        self.assertEqual(s["first_prompts"], [])

    def test_wrapper_prompts_are_not_corrections(self):
        self.write("s1.jsonl", [
            skill_call("alpha", "t1"),
            user("This session is being continued ... [Request interrupted by user for tool use]"),
            user("<command-name>/stop</command-name> no"),
            user("Caveat: no"),
            user("fine"),
            user("nope"),  # 2nd real prompt after the skill: still in window
        ])
        s = self.run_summary()
        self.assertEqual(s["corrections"]["total"], 1)
        self.assertEqual(s["corrections"]["near_skill"], {"alpha": 1})

    def test_keyword_snippets_scrubbed(self):
        secret = "sk-ant-api03-" + "A1b2C3d4" * 10
        self.write("s1.jsonl", [
            user("debug this " + secret),
            user(("tok " + "ghp_" + "a1B2" * 10 + " ") * 40 + "then DEBUG here"),
            user(("Zq9" * 11 + " ") * 7 + "x" * 150 + " then debug it"),
            user("nothing relevant"),
        ])
        s = self.run_summary(kw=["debug"])
        self.assertEqual(s["matched_moments"], 3)
        self.assertEqual(len(s["snippets"]), 3)
        for sn in s["snippets"]:
            self.assertIn("debug", sn.lower())
            self.assertNotIn("sk-ant", sn)
            self.assertNotIn("ghp_", sn)
            self.assertLessEqual(len(sn), 200)

    def test_bad_line_and_huge_line(self):
        huge = json.dumps({"type": "user", "isSidechain": False,
                           "message": {"content": [{"type": "tool_result",
                                                    "content": "x" * 1_500_000}]}})
        self.write("s1.jsonl", [
            user("first"),
            '{"type":"user","message":{"content":"trunc',
            huge,
            '{"type":"api-request-blob","data":"' + "y" * 1000 + '"}',
            user("second"),
        ])
        s = self.run_summary()
        self.assertEqual(s["first_prompts"], ["first", "second"])

    def test_space_after_colon_json(self):
        self.write("s1.jsonl", [json.dumps(user("spaced"))])
        self.assertEqual(self.run_summary()["first_prompts"], ["spaced"])

    def test_not_enough_history(self):
        self.write("s1.jsonl", [user("hi")])
        s = self.run_summary()
        self.assertFalse(s["enough_history"])

    def test_enough_history(self):
        for i in range(10):
            self.write(f"s{i}.jsonl", [user("hi", ts=f"2026-11-{i + 1:02d}T10:00:00.000Z")])
        s = self.run_summary()
        self.assertTrue(s["enough_history"])

    def test_slash_invoked_skill_counts(self):
        slash = ("<command-message>brainstorming</command-message>\n"
                 "<command-name>/superpowers:brainstorming</command-name>\n"
                 "<command-args>a feature</command-args>")
        self.write("s1.jsonl", [
            user(slash, ts="2026-12-02T10:00:00.000Z"),
            user("no, that's wrong"),
            user("<command-name>/clear</command-name>"),
        ])
        self.write("s2.jsonl", [user("<command-name>/alpha</command-name>"),
                                user("<command-name>/writing-plans</command-name>")])
        s = self.run_summary(installed=["superpowers:brainstorming", "superpowers:writing-plans",
                                        "alpha", "gamma"])
        fired = {f["name"]: f for f in s["skills_fired"]}
        self.assertEqual(set(fired), {"superpowers:brainstorming", "superpowers:writing-plans", "alpha"})
        b = fired["superpowers:brainstorming"]
        self.assertEqual((b["count"], b["sessions"], b["slash"], b["last"]), (1, 1, 1, "2026-12-02"))
        self.assertEqual(s["corrections"]["near_skill"], {"superpowers:brainstorming": 1})
        self.assertEqual(s["never_fired"], ["gamma"])
        self.assertEqual(s["first_prompts"], ["no, that's wrong"])

    def test_skill_tool_calls_have_zero_slash(self):
        self.write("s1.jsonl", [skill_call("alpha", "t1")])
        self.assertEqual(self.run_summary()["skills_fired"][0]["slash"], 0)

    def test_keywords_match_at_word_start_and_sessions(self):
        self.write("s1.jsonl", [user("Planning the release"), user("write the plan"),
                                user("unplanned and replan")])
        self.write("s2.jsonl", [user("nothing here"), user("explanation only")])
        self.write("s3.jsonl", [user("a SPEC first")])
        s = self.run_summary(kw=["plan", "Spec "])
        self.assertEqual(s["keywords"], ["plan", "spec"])
        self.assertEqual(s["matched_moments"], 3)
        self.assertEqual(s["matched_sessions"], 2)
        self.assertEqual(len(s["snippets"]), 3)

    def test_no_keywords_no_matches(self):
        self.write("s1.jsonl", [user("plan")])
        s = self.run_summary()
        self.assertEqual((s["keywords"], s["matched_moments"], s["matched_sessions"]), ([], 0, 0))


    def test_secret_cut_at_window_edge_does_not_leak(self):
        # The secret starts more than 300 chars before the keyword; scrubbing the digits
        # between them shrinks the gap so the window's start lands in the snippet.
        frag = "zqzqzqzqzqzqzqzqzqzqzqzqzq"
        text = "sk-ant-api03-" + frag * 4 + " " + "7" * 290 + " debug this"
        self.write("s1.jsonl", [user(text)])
        s = self.run_summary(kw=["debug"])
        self.assertEqual(len(s["snippets"]), 1)
        self.assertNotIn("zqzq", s["snippets"][0])
        self.assertIn("debug", s["snippets"][0])

    def test_over_long_line_skipped_next_lines_read(self):
        big = json.dumps(user("huge prompt " + "x" * (9 * 1024 * 1024)), separators=(",", ":"))
        self.write("s1.jsonl", [user("first"), big, user("second"), user("third")])
        s = self.run_summary()
        self.assertEqual(s["first_prompts"], ["first", "second", "third"])

    def test_nested_user_mark_in_assistant_record(self):
        rec = skill_call("alpha", "t1")
        rec["message"]["content"][0]["input"]["example"] = {"type": "user", "note": "tool_result"}
        self.write("s1.jsonl", [rec])
        s = self.run_summary(installed=["alpha"])
        self.assertEqual([f["name"] for f in s["skills_fired"]], ["alpha"])
        self.assertEqual(s["tool_mix"], [["Skill", 1]])

    def test_wrapper_with_leading_whitespace(self):
        self.write("s1.jsonl", [
            skill_call("alpha", "t1"),
            user("\n  This session is being continued ... no"),
            user("  Caveat: no"),
            user("real"),
        ])
        s = self.run_summary()
        self.assertEqual(s["first_prompts"], ["real"])
        self.assertEqual(s["corrections"]["total"], 0)

    def test_resubmitted_prompt_counts_once(self):
        self.write("s1.jsonl", [
            user("no, that's wrong", parentUuid="p1", uuid="u1"),
            user("no, that's wrong", parentUuid="p1", uuid="u2"),  # same prompt sent again
            user("no, that's wrong", parentUuid="p2", uuid="u3"),  # a new turn
        ])
        s = self.run_summary()
        self.assertEqual(s["corrections"]["total"], 2)
        self.assertEqual(len(s["first_prompts"]), 2)

    def test_days_measured_up_to_now(self):
        self.write("s1.jsonl", [user("hi", ts="2026-12-07T10:00:00.000Z")])
        self.assertEqual(self.run_summary()["days"], 2)
        # a stamp later than now (clock skew) still counts its own day
        self.write("s2.jsonl", [user("hi", ts="2026-12-09T10:00:00.000Z")])
        self.assertEqual(self.run_summary()["days"], 3)

    def test_pasted_content_prompt_counts(self):
        self.write("s1.jsonl", [
            user("\n\n<pasted_content id=1>long paste</pasted_content> plan this"),
            user("<pasted_content>x</pasted_content> also a plan"),
            user("  <command-name>/clear</command-name>"),
            user("\n<local-command-stdout>plan</local-command-stdout>"),
            user("\t<system-reminder>plan</system-reminder>"),
            user(" <bash-input>plan</bash-input>"),
            user("\n<task-notification>plan</task-notification>"),
            user(" <user-prompt-submit-hook>plan</user-prompt-submit-hook>"),
            user("<div>plan markup</div>"),
            user("<artifact-content-authored-by-others/>\nplan from someone else"),
        ])
        s = self.run_summary(kw=["plan"])
        self.assertEqual(s["matched_moments"], 3)
        self.assertEqual(len(s["first_prompts"]), 3)

if __name__ == "__main__":
    unittest.main()

    def test_agents_used_and_plugins_used(self):
        self.write("s1.jsonl", [agent_call("Agent", "egm:egm-design", "a1"),
                                agent_call("Agent", "egm:egm-design", "a2"),
                                agent_call("Agent", "general-purpose", "a3")])
        s = self.run_summary()
        self.assertEqual(s["agents_used"], {"egm:egm-design": {"count": 2, "sessions": 1,
                                                                "last": "2026-12-03"}})
        self.assertEqual(s["plugins_used"]["egm"],
                         {"sessions": 1, "last": "2026-12-03", "via": ["agents"]})

    def test_sidechain_agent_not_counted(self):
        self.write("s1.jsonl", [agent_call("Agent", "egm:egm-design", "a1", sidechain=True)])
        s = self.run_summary()
        self.assertEqual(s["agents_used"], {})
        self.assertEqual(s["plugins_used"], {})

    def test_task_counts_like_agent(self):
        self.write("s1.jsonl", [agent_call("Task", "egm:egm-design", "a1")])
        self.assertEqual(self.run_summary()["agents_used"]["egm:egm-design"]["count"], 1)

    def test_plugins_used_merges_skills_and_agents(self):
        self.write("s1.jsonl", [skill_call("egm:foo", "t1", "m1", ts="2026-12-05T10:00:00.000Z")])
        self.write("s2.jsonl", [agent_call("Agent", "egm:egm-design", "a1")])
        e = self.run_summary()["plugins_used"]["egm"]
        self.assertEqual(e, {"sessions": 2, "last": "2026-12-05", "via": ["skills", "agents"]})

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scan  # noqa: E402

T = "2026-01-01T00:00:00.000Z"
IMG = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AA=="}}


def rec(**kw):
    return {"uuid": kw.pop("uuid"), "timestamp": T, "isSidechain": False, **kw}


def scan_rows(records, keep=("behavior",)):
    """The scan's rows, without the cost breakdown rows unless `keep` is empty (their own tests read them)."""
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r) for r in records))
    try:
        return [r for r in scan.rows(f.name) if r[1] not in keep]
    finally:
        os.unlink(f.name)


def breakdown(records):
    """{owner: {label: cost}} from the scan's behavior rows, with the matching tokens row's cost to compare."""
    rows = scan_rows(records, keep=())
    spent = {r[0]: json.loads(r[2]) for r in rows if r[1] == "behavior"}
    costs = {r[0]: int(r[2].split()[-1]) for r in rows if r[1] == "tokens"}
    return spent, costs


def use(**kw):
    u = {"input_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 0}
    u.update(kw)
    return u


class ScanTest(unittest.TestCase):
    def test_timestamp_is_fourth_element(self):
        out = scan_rows([
            rec(uuid="u1", type="user", message={"content": "hello"}),
            rec(uuid="a1", type="assistant", message={"content": [{"type": "text", "text": "# Title\nbody"}]}),
        ])
        self.assertEqual(out, [["u1", "prompt", "hello", T], ["a1", "reply", "# Title", T]])

    def test_missing_timestamp_is_empty_string(self):
        r = rec(uuid="u1", type="user", message={"content": "hi"})
        del r["timestamp"]
        self.assertEqual(scan_rows([r]), [["u1", "prompt", "hi", ""]])

    # /rewind appends nothing: the next prompt's parentUuid points back at the rewind point, the rewound rows stay in the file
    def test_rows_a_rewind_left_behind_are_dropped(self):
        out = scan_rows([
            rec(uuid="u1", parentUuid=None, type="user", message={"content": "first"}),
            rec(uuid="a1", parentUuid="u1", type="assistant", message={"content": [{"type": "text", "text": "ok"}]}),
            rec(uuid="u2", parentUuid="a1", type="user", message={"content": "rewound"}),
            rec(uuid="a2", parentUuid="u2", type="assistant", message={"content": [{"type": "text", "text": "gone"}]}),
            # the active branch runs through a tool result, a line the scan otherwise skips
            rec(uuid="t1", parentUuid="a1", type="user", message={"content": [{"type": "tool_result", "tool_use_id": "x", "content": "r"}]}),
            rec(uuid="u3", parentUuid="t1", type="user", message={"content": "again"}),
        ])
        self.assertEqual([r[0] for r in out], ["u1", "a1", "u3"])

    def test_rows_before_a_compact_boundary_stay_on_the_branch(self):
        out = scan_rows([
            rec(uuid="u1", parentUuid=None, type="user", message={"content": "old"}),
            rec(uuid="a1", parentUuid="u1", type="assistant", message={"content": [{"type": "text", "text": "ok"}]}),
            rec(uuid="b1", parentUuid=None, logicalParentUuid="a1", type="system", subtype="compact_boundary",
                content="Conversation compacted", compactMetadata={"trigger": "manual"}),
            rec(uuid="u2", parentUuid="b1", type="user", message={"content": "new"}),
        ])
        self.assertEqual([r[0] for r in out], ["u1", "a1", "b1", "u2"])

    def test_compact_boundary_row_and_summary_skipped(self):
        out = scan_rows([
            rec(uuid="s1", type="user", isCompactSummary=True, message={"content": "This session is being continued..."}),
            rec(uuid="b1", type="system", subtype="compact_boundary", content="Conversation compacted",
                compactMetadata={"trigger": "manual"}),
            rec(uuid="u1", type="user", message={"content": "next"}),
        ])
        self.assertEqual(out, [["b1", "compact", "manual", T], ["u1", "prompt", "next", T]])

    # a typed turn and a mid-turn message, each as plain text, image only, image + text and text + image
    SHAPES = [
        ("plain", "plain"),
        ([{"type": "text", "text": "plain"}], "plain"),
        ([IMG], "[Image]"),
        ([IMG, {"type": "text", "text": "after"}], "after"),
        ([{"type": "text", "text": "before"}, IMG], "before"),
    ]

    def test_typed_turn_shapes_yield_a_string_prompt(self):
        out = scan_rows([rec(uuid=f"u{i}", type="user", message={"content": c}) for i, (c, _) in enumerate(self.SHAPES)])
        self.assertEqual(out, [[f"u{i}", "prompt", want, T] for i, (_, want) in enumerate(self.SHAPES)])

    def test_mid_turn_shapes_yield_a_string_prompt(self):
        out = scan_rows([
            rec(uuid=f"q{i}", type="attachment", attachment={"type": "queued_command", "humanTurn": True, "prompt": c})
            for i, (c, _) in enumerate(self.SHAPES)
        ])
        self.assertEqual(out, [[f"q{i}", "prompt", want, T] for i, (_, want) in enumerate(self.SHAPES)])

    def test_reply_that_ends_its_turn_is_an_answer(self):
        out = scan_rows([
            rec(uuid="a1", type="assistant", message={"stop_reason": "tool_use", "content": [{"type": "text", "text": "Checking."}]}),
            rec(uuid="a2", type="assistant", message={"stop_reason": "end_turn", "content": [{"type": "text", "text": "Done."}]}),
        ])
        self.assertEqual(out, [["a1", "reply", "Checking.", T], ["a2", "answer", "Done.", T]])

    def test_subagent_transcripts_follow_the_main_rows_under_their_agent_id(self):
        with tempfile.TemporaryDirectory() as d:
            main = os.path.join(d, "sess.jsonl")
            os.makedirs(os.path.join(d, "sess", "subagents"))
            with open(main, "w", encoding="utf-8") as f:
                f.write(json.dumps(rec(uuid="u1", type="user", message={"content": "go"})))
            sub = os.path.join(d, "sess", "subagents", "agent-abc.jsonl")
            side = {"isSidechain": True, "agentId": "abc"}
            with open(sub, "w", encoding="utf-8") as f:
                f.write("\n".join(json.dumps({**rec(uuid=u, **kw), **side}) for u, kw in [
                    ("s0", dict(type="user", message={"content": "worker_id: T5\ntask: read the spec"})),
                    ("s1", dict(type="assistant", message={"stop_reason": "end_turn", "content": [{"type": "text", "text": "Done."}]})),
                ]))
            with open(os.path.join(d, "sess", "subagents", "agent-abc.meta.json"), "w", encoding="utf-8") as f:
                json.dump({"description": "T5 controller refactor"}, f)
            self.assertEqual(
                list(scan.all_rows(main)),
                [["u1", "prompt", "go", T], ["s0", "prompt", "T5 controller refactor", T, "abc"], ["s1", "answer", "Done.", T, "abc"]],
            )

    def test_turn_tokens_follow_each_prompt_counting_each_call_once(self):
        def call(uuid, mid, out, text=None):
            content = [{"type": "text", "text": text}] if text else [{"type": "tool_use", "id": uuid, "name": "Bash", "input": {}}]
            usage = {"input_tokens": 10, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 4, "output_tokens": out}
            return rec(uuid=uuid, type="assistant", message={"id": mid, "content": content, "usage": usage})
        out = scan_rows([
            rec(uuid="u1", type="user", message={"content": "one"}),
            call("a1", "m1", 1, "Checking."), call("a2", "m1", 7), call("a3", "m2", 3, "Done."),
            rec(uuid="u2", type="user", message={"content": "two"}),
        ])
        self.assertEqual(out, [
            ["u1", "prompt", "one", T], ["a1", "reply", "Checking.", T], ["a3", "reply", "Done.", T],
            # input, cache read, cache write, output, then the cost-weighted sum: 20 + 200*0.1 + 8*1.25 + 10*5
            ["u1", "tokens", "20 200 8 10 100", ""], ["u2", "prompt", "two", T],
        ])

    @staticmethod
    def answer(uuid, mid, usage, text="Done."):
        return rec(uuid=uuid, type="assistant", message={"id": mid, "stop_reason": "end_turn", "content": [{"type": "text", "text": text}], "usage": usage})

    # a background agent's hand-back starts a turn with no prompt row: its usage goes to that turn's own answer
    def test_a_turn_after_the_prompts_answer_counts_toward_its_own_answer(self):
        u = {"input_tokens": 10, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 2}
        # a 1h cache write weighs 2, a 5m one 1.25
        bg = {"input_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 12,
              "cache_creation": {"ephemeral_5m_input_tokens": 4, "ephemeral_1h_input_tokens": 8}, "output_tokens": 1}
        out = scan_rows([
            rec(uuid="u1", type="user", message={"content": "one"}),
            self.answer("a1", "m1", u),
            rec(uuid="n1", type="user", origin={"kind": "task-notification"}, message={"content": "<task-notification>done</task-notification>"}),
            self.answer("a2", "m2", bg, "Agent finished."),
            rec(uuid="u2", type="user", message={"content": "two"}),
        ])
        self.assertEqual(out, [
            ["u1", "prompt", "one", T], ["a1", "answer", "Done.", T],
            ["u1", "tokens", "10 0 0 2 20", ""], ["a2", "answer", "Agent finished.", T],
            ["a2", "tokens", "0 0 12 1 26", ""], ["u2", "prompt", "two", T],
        ])

    # no answer text to carry it: the turn's usage goes back to the prompt as a second tokens row
    def test_a_background_turn_with_no_answer_counts_toward_the_prompt(self):
        u = {"input_tokens": 10, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 0}
        tool = rec(uuid="a2", type="assistant", message={"id": "m2", "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {}}], "usage": u})
        out = scan_rows([rec(uuid="u1", type="user", message={"content": "one"}), self.answer("a1", "m1", u), tool])
        self.assertEqual(out, [
            ["u1", "prompt", "one", T], ["a1", "answer", "Done.", T],
            ["u1", "tokens", "10 0 0 0 10", ""], ["u1", "tokens", "10 0 0 0 10", ""],
        ])

    def test_image_with_blank_text_still_yields_a_prompt(self):
        out = scan_rows([rec(uuid="u1", type="user", message={"content": [{"type": "text", "text": "  "}, IMG]})])
        self.assertEqual(out, [["u1", "prompt", "[Image]", T]])


class BreakdownTest(unittest.TestCase):
    def call(self, uuid, mid, usage, tools=(), ts=T, model="m", answer=False):
        content = [{"type": "tool_use", "id": tid, "name": name, "input": args} for tid, name, args in tools] or [{"type": "text", "text": "ok"}]
        msg = {"id": mid, "model": model, "content": content, "usage": usage}
        if answer:
            msg["stop_reason"] = "end_turn"
        return {**rec(uuid=uuid, type="assistant", message=msg), "timestamp": ts}

    def result(self, uuid, tool_id, text):
        return rec(uuid=uuid, type="user", message={"content": [{"type": "tool_result", "tool_use_id": tool_id, "content": text}]})

    def test_the_breakdown_adds_up_to_the_turns_cost(self):
        spent, costs = breakdown([
            rec(uuid="u1", type="user", message={"content": "go"}),
            self.call("a1", "m1", use(cache_creation_input_tokens=40, output_tokens=4), [("t1", "Bash", {"command": "cd /x && git log"})]),
            self.result("r1", "t1", "x" * 400),
            self.call("a2", "m2", use(cache_read_input_tokens=1000, cache_creation_input_tokens=100, output_tokens=2), answer=True),
        ])
        self.assertAlmostEqual(sum(spent["u1"].values()), costs["u1"], delta=2)

    def test_a_tools_result_and_the_call_that_made_it_go_to_the_tool(self):
        spent, _ = breakdown([
            rec(uuid="u1", type="user", message={"content": "go"}),
            self.call("a1", "m1", use(cache_creation_input_tokens=10, output_tokens=10),
                      [("t1", "Bash", {"command": "cd /repo && git log"}), ("t2", "mcp__claude-in-chrome__computer", {})]),
            self.result("r1", "t1", "x" * 4000),
            self.result("r2", "t2", "y" * 40),
            self.call("a2", "m2", use(cache_read_input_tokens=10, cache_creation_input_tokens=1010, output_tokens=1), answer=True),
        ])
        b = spent["u1"]
        # the call's output splits between its two tools; the 1000-token git result outweighs the 10-token click
        self.assertIn("Bash git", b)
        self.assertIn("MCP claude-in-chrome", b)
        self.assertGreater(b["Bash git"], b["MCP claude-in-chrome"])
        self.assertIn("re-read", b)

    def test_a_cache_write_far_beyond_whats_new_is_a_rebuild_named_by_its_cause(self):
        later = "2026-01-01T01:30:00.000Z"
        spent, _ = breakdown([
            rec(uuid="u1", type="user", message={"content": "one"}),
            self.call("a1", "m1", use(cache_creation_input_tokens=30000, output_tokens=1), answer=True),
            {**rec(uuid="u2", type="user", message={"content": "two"}), "timestamp": later},
            self.call("a2", "m2", use(cache_creation_input_tokens=50000, output_tokens=1), ts=later, answer=True),
            rec(uuid="u3", type="user", message={"content": "three"}),
            self.call("a3", "m3", use(cache_creation_input_tokens=50000, output_tokens=1), ts=later, model="other", answer=True),
        ])
        self.assertIn("setup", spent["u1"])
        self.assertIn("rebuild (idle)", spent["u2"])
        self.assertIn("rebuild (model)", spent["u3"])

    def test_a_bash_label_skips_cd_and_env_assignments(self):
        self.assertEqual(scan.label("Bash", {"command": "cd ~/a 2>/dev/null && FOO=1 python3 x.py"}), "Bash python3")
        self.assertEqual(scan.label("mcp__claude_ai_Atlassian__getJiraIssue", {}), "MCP Atlassian")
        self.assertEqual(scan.label("Read", {"file_path": "/x"}), "Read")

    def test_a_big_write_after_a_full_cache_hit_is_what_came_in_not_a_rebuild(self):
        # the whole previous context read back: the 40k written is new content estimated too small (an image, a PDF)
        spent, _ = breakdown([
            rec(uuid="u1", type="user", message={"content": "one"}),
            self.call("a1", "m1", use(cache_creation_input_tokens=30000, output_tokens=1), answer=True),
            rec(uuid="u2", type="user", message={"content": "two"}),
            self.call("a2", "m2", use(cache_read_input_tokens=30001, cache_creation_input_tokens=40000, output_tokens=1), answer=True),
        ])
        self.assertFalse([k for k in spent["u2"] if k.startswith("rebuild")])
        self.assertIn("input", spent["u2"])

    def test_an_output_style_or_model_setting_change_is_a_config_rebuild(self):
        spent, _ = breakdown([
            rec(uuid="u1", type="user", message={"content": "one"}),
            self.call("a1", "m1", use(cache_creation_input_tokens=30000, output_tokens=1), answer=True),
            rec(uuid="x1", type="attachment", attachment={"type": "output_style", "style": "concise"}),
            rec(uuid="u2", type="user", message={"content": "two"}),
            self.call("a2", "m2", use(cache_read_input_tokens=3000, cache_creation_input_tokens=30000, output_tokens=1), answer=True),
        ])
        self.assertIn("rebuild (config)", spent["u2"])

    def test_a_context_cut_by_half_without_a_boundary_row_is_a_compact_rebuild(self):
        spent, _ = breakdown([
            rec(uuid="u1", type="user", message={"content": "one"}),
            self.call("a1", "m1", use(cache_creation_input_tokens=100000, output_tokens=1), answer=True),
            rec(uuid="u2", type="user", message={"content": "two"}),
            self.call("a2", "m2", use(cache_read_input_tokens=3000, cache_creation_input_tokens=30000, output_tokens=1), answer=True),
        ])
        self.assertIn("rebuild (compact)", spent["u2"])

    def test_a_bash_label_finds_the_program_past_shell_setup(self):
        cases = {
            "B=$(cat ~/.config/x/nginx_basic_auth); curl -s -u \"$B\" https://x": "curl",
            "T=$(mktemp -d); cd $T && unzip -q a.zip": "unzip",
            "export X=1; ls -la": "ls",
            "FOO=1 BAR=\"a b\" npm test": "npm",
            "sudo -u root launchctl list": "launchctl",
            "env A=1 /usr/bin/python3 x.py": "python3",
            "(cd x && make)": "make",
            "echo \"a;b\" | grep a": "echo",
            "# note\ngit status": "git",
            "for f in a b; do wc -l $f; done": "wc",
            "if [ -x x ]; then make; fi": "make",
            "[ -d x ] && ls x": "ls",
        }
        for cmd, head in cases.items():
            self.assertEqual(scan.label("Bash", {"command": cmd}), "Bash " + head, cmd)
        self.assertEqual(scan.label("Bash", {"command": "cd /x"}), "Bash")

    def test_an_image_counts_as_one_image_not_its_base64(self):
        self.assertEqual(scan.size([IMG, {"type": "text", "text": "abcd"}]), scan.IMAGE_TOKENS + 1)
        self.assertLess(scan.size('{"data": "' + "A" * 100000 + '"}'), scan.IMAGE_TOKENS + 10)


if __name__ == "__main__":
    unittest.main()

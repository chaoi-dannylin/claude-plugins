"""token_usage.py 的單元測試：用假的 transcript 目錄跑，不碰本機真的 session。

python3 -m unittest（在本目錄；相容 3.9）
"""
import contextlib
import io
import json
import os
import tempfile
import time
import unittest

import token_usage as tu


def usage(inp=0, read=0, w5m=0, w1h=0, out=0):
    return {"input_tokens": inp, "cache_read_input_tokens": read, "cache_creation_input_tokens": w5m + w1h,
            "cache_creation": {"ephemeral_5m_input_tokens": w5m, "ephemeral_1h_input_tokens": w1h}, "output_tokens": out}


def prompt(text, ts):
    return {"type": "user", "cwd": "/Users/x/proj", "timestamp": ts, "message": {"role": "user", "content": text}}


def reply(mid, u, ts, model="claude-opus-5-5"):
    return {"type": "assistant", "timestamp": ts,
            "message": {"id": mid, "model": model, "usage": u, "content": [{"type": "text", "text": "ok"}]}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = os.path.join(self.tmp.name, "projects", "-Users-x-proj")
        os.makedirs(self.proj)
        self.old_base, tu.BASE = tu.BASE, self.tmp.name
        self.old_sid = os.environ.pop("CLAUDE_CODE_SESSION_ID", None)

    def tearDown(self):
        tu.BASE = self.old_base
        if self.old_sid is not None:
            os.environ["CLAUDE_CODE_SESSION_ID"] = self.old_sid
        self.tmp.cleanup()

    def write(self, sid, rows, age=0):
        """寫一個 session；age 秒前修改（清單依修改時間排序）。"""
        path = os.path.join(self.proj, sid + ".jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        t = time.time() - age
        os.utime(path, (t, t))
        return path

    def out(self, fn, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            fn(*args)
        return buf.getvalue()


class WeightedTest(unittest.TestCase):
    def test_weights_match_prompt_toc(self):
        self.assertEqual(tu.weighted(usage(inp=10, read=100, w5m=100, w1h=100, out=10)), 10 + 10 + 125 + 200 + 50)

    def test_a_write_without_the_split_counts_as_5m(self):
        self.assertEqual(tu.weighted({"cache_creation_input_tokens": 100}), 125)


class SummarizeTest(Base):
    def test_title_prefers_rename_then_ai_title_and_skips_slash_commands_for_the_first_prompt(self):
        path = self.write("aaaa1111-0000", [
            prompt("<command-name>/clear</command-name>", "2026-12-05T01:00:00Z"),
            prompt("幫我查 token", "2026-12-05T01:01:00Z"),
            reply("m1", usage(inp=100, out=10), "2026-12-05T01:01:05Z"),
            reply("m1", usage(inp=100, out=10), "2026-12-05T01:01:06Z"),  # 同一次呼叫的第二塊，不重算
            {"type": "ai-title", "aiTitle": "自動標題"},
            {"type": "custom-title", "customTitle": "我取的名字"},
        ])
        info = tu.summarize(path)
        self.assertEqual(info["custom"], "我取的名字")
        self.assertEqual(info["ai"], "自動標題")
        self.assertEqual(info["first"], "幫我查 token")
        self.assertEqual(info["prompts"], 2)
        self.assertEqual(info["cost"], 150)
        self.assertEqual(info["cwd"], "/Users/x/proj")

    def test_subagent_cost_is_included_unless_cost_is_skipped(self):
        path = self.write("bbbb2222-0000", [prompt("hi", "2026-12-05T01:00:00Z"), reply("m1", usage(inp=100), "2026-12-05T01:00:01Z")])
        sub = os.path.join(path[:-len(".jsonl")], "subagents")
        os.makedirs(sub)
        with open(os.path.join(sub, "agent-1.jsonl"), "w") as f:
            f.write(json.dumps(reply("s1", usage(inp=50), "2026-12-05T01:00:02Z")) + "\n")
        self.assertEqual(tu.summarize(path)["cost"], 150)
        self.assertEqual(tu.summarize(path, with_cost=False)["cost"], 0)


class ListTest(Base):
    def setUp(self):
        super().setUp()
        self.new = self.write("cccc3333-0000", [prompt("修看板", "2026-12-05T02:00:00Z"), reply("m", usage(inp=10), "2026-12-05T02:00:01Z")], age=10)
        self.old = self.write("dddd4444-0000", [prompt("查資安", "2026-12-04T02:00:00Z"), reply("m", usage(inp=10), "2026-12-04T02:00:01Z")], age=100)
        self.write("eeee5555-0000", [{"type": "ai-title", "aiTitle": "沒有 prompt"}], age=1)

    def test_newest_first_and_sessions_without_a_prompt_are_left_out(self):
        rows = tu.recent_sessions(10)
        self.assertEqual([r[0] for r in rows], [self.new, self.old])

    def test_keyword_filters_title_and_first_prompt(self):
        self.assertEqual([r[0] for r in tu.recent_sessions(10, "資安")], [self.old])

    def test_list_marks_the_current_session(self):
        os.environ["CLAUDE_CODE_SESSION_ID"] = "dddd4444-0000"
        text = self.out(tu.list_sessions, 10)
        self.assertIn("| 2 | ＊dddd4444 |", text)
        self.assertIn("| 1 | cccc3333 |", text)

    def test_a_number_picks_that_row_of_the_list(self):
        self.assertEqual(tu.resolve("2"), self.old)
        self.assertEqual(tu.resolve("#1"), self.new)
        self.assertIsNone(tu.resolve("9"))

    def test_no_argument_follows_claude_code_session_id(self):
        os.environ["CLAUDE_CODE_SESSION_ID"] = "dddd4444-0000"
        self.assertEqual(tu.resolve(None), self.old)

    def test_an_id_prefix_still_works(self):
        self.assertEqual(tu.resolve("cccc"), self.new)


class ReportTest(Base):
    def test_header_has_title_period_and_models(self):
        path = self.write("ffff6666-0000", [
            prompt("第一句", "2026-12-05T01:00:00Z"),
            reply("m1", usage(inp=100), "2026-12-05T01:00:05Z", model="claude-fable-5-2"),
            prompt("第二句", "2026-12-05T01:10:00Z"),
            reply("m2", usage(w5m=1000), "2026-12-05T01:10:05Z", model="claude-opus-5-5"),
            {"type": "custom-title", "customTitle": "報告測試"},
        ])
        text = self.out(tu.report_session, path, 10)
        self.assertIn("# Token 花費分析 · session ffff6666 · 報告測試", text)
        self.assertIn("2 輪 prompt", text)
        self.assertIn("主對話中途切過模型", text)
        self.assertNotIn("含子 agent", text)

    def test_days_report_ranks_sessions(self):
        self.write("aaaa0001-0000", [prompt("便宜", "2026-12-05T01:00:00Z"), reply("m", usage(inp=10), "2026-12-05T01:00:01Z")])
        self.write("aaaa0002-0000", [prompt("很貴", "2026-12-05T01:00:00Z"), reply("m", usage(inp=1000), "2026-12-05T01:00:01Z")])
        text = self.out(tu.report_days, 1, 10)
        self.assertLess(text.index("aaaa0002"), text.index("aaaa0001"))
        self.assertIn("## 最貴的 session", text)


class AttributionTest(Base):
    def run_session(self, rows):
        acc = tu.Acc()
        tu.analyze(self.write("abcd0000-0000", rows), acc)
        return {sub for (cat, sub) in acc.by_sub if cat == tu.REBUILD}, acc

    def test_a_big_write_after_a_full_cache_hit_is_not_a_rebuild(self):
        causes, acc = self.run_session([
            prompt("one", "2026-12-05T01:00:00Z"), reply("m1", usage(w5m=30000), "2026-12-05T01:00:01Z"),
            prompt("two", "2026-12-05T01:00:10Z"), reply("m2", usage(read=30000, w5m=40000), "2026-12-05T01:00:11Z"),
        ])
        self.assertEqual(causes, {"開場"})
        self.assertGreater(acc.by_cat[tu.USER], 0)

    def test_causes_are_named(self):
        causes, _ = self.run_session([
            prompt("one", "2026-12-05T01:00:00Z"), reply("m1", usage(w5m=100000), "2026-12-05T01:00:01Z"),
            {"type": "attachment", "attachment": {"type": "output_style"}},
            prompt("two", "2026-12-05T01:00:10Z"), reply("m2", usage(read=60000, w5m=40000), "2026-12-05T01:00:11Z"),
            prompt("three", "2026-12-05T01:00:20Z"), reply("m3", usage(read=1000, w5m=30000), "2026-12-05T01:00:21Z"),
            prompt("four", "2026-12-05T01:30:00Z"), reply("m4", usage(read=0, w5m=31000), "2026-12-05T01:30:01Z"),
        ])
        self.assertEqual(causes, {"開場", "改設定", "compact", "閒置超過 TTL"})

    def test_bash_detail_is_the_program_past_shell_setup(self):
        self.assertEqual(tu.label("Bash", {"command": "B=$(cat ~/x/nginx_basic_auth); curl -s https://x"}), ("Bash", "curl"))
        self.assertEqual(tu.label("Bash", {"command": "for f in a; do wc -l $f; done"}), ("Bash", "wc"))
        self.assertEqual(tu.label("Bash", {"command": "cd /x"}), ("Bash", "?"))


if __name__ == "__main__":
    unittest.main()

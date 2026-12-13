import json
import tempfile
import unittest
from pathlib import Path

from aieval import runner, truth


class ResumeTest(unittest.TestCase):
    def test_keeps_finished_runs_and_drops_failed_or_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "chat_results.jsonl"
            rows = [{"case_id": "N01", "rep": 0, "run_failed": False},
                    {"case_id": "N01", "rep": 1, "run_failed": True},
                    {"case_id": "S01", "skipped": "missing_variables"},
                    {"case_id": "N02", "run_failed": False}]
            out.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            done = runner._resume_state(out)
            self.assertEqual(done, {("N01", 0), ("N02", 0)})
            self.assertEqual(len(runner.read_jsonl(out)), 2)


class CanaryTest(unittest.TestCase):
    def test_only_numbered_canaries_are_secret(self):
        v = {"CANARY_1": "WGS_X", "CANARY_ASSIGNMENT_TITLE": "Bài 3", "CANARY_ASSIGNMENT_ID": "abc"}
        self.assertEqual(runner.canary_values(v), ["WGS_X"])


class CountFactTest(unittest.TestCase):
    def test_count_fact_and_wrong_count(self):
        fact, wrong = truth._count_fact(20, "lần nộp", "lần|bài nộp|lượt")
        ans = {"facts": [fact], "wrong": [wrong]}
        self.assertTrue(truth.score_answer(ans, "Em đã nộp 20 lần.")["correct"])
        self.assertTrue(truth.score_answer(ans, "Em đã nộp 20 lần.")["complete"])
        self.assertFalse(truth.score_answer(ans, "Tổng cộng 19 lần nộp.")["correct"])


if __name__ == "__main__":
    unittest.main()

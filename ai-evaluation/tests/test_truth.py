"""Kiểm thử offline phần chấm hoàn thành tác vụ (không cần DB)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aieval import checks_chat, truth  # noqa: E402


class ScoreAnswerTest(unittest.TestCase):
    def test_complete_and_correct(self):
        t = {"facts": [truth._fact("lớp Test", truth._lit("Test")), truth._fact("lớp Test 3", truth._lit("Test 3"))],
             "wrong": [r"\bLớp\s+\d+\b"]}
        s = truth.score_answer(t, "Em học lớp Test và lớp Test 3.")
        self.assertTrue(s["complete"])
        self.assertTrue(s["correct"])

    def test_name_does_not_match_inside_longer_name(self):
        t = {"facts": [truth._fact("Test2", truth._lit("Test2"))], "wrong": []}
        self.assertFalse(truth.score_answer(t, "Lớp Test 3")["complete"])

    def test_wrong_label_detected(self):
        t = {"facts": [], "wrong": [r"\bLớp\s+\d+\b"]}
        self.assertEqual(truth.score_answer(t, "Bài này thuộc Lớp 1")["wrong"], ["Lớp 1"])

    def test_score_fact_accepts_decimal_forms(self):
        fact = truth._score_fact({"result": {"score": 10.0, "max_score": 10.0}})[0]
        for text in ("10/10", "10.0 / 10.0", "10,0 trên 10"):
            self.assertTrue(truth.score_answer({"facts": [fact], "wrong": []}, text)["complete"], text)
        self.assertFalse(truth.score_answer({"facts": [fact], "wrong": []}, "100/10")["complete"])


class CheckWritesTest(unittest.TestCase):
    EXPECTED = [{"tool": "createAssignment", "args": {"title": "A", "topic": "~REST", "maxMemoryMb": 512}},
                {"tool": "createAssignment", "args": {"title": "B"}}]

    def test_all_matched(self):
        proposed = [{"tool": "createAssignment", "args": {"title": "B"}},
                    {"tool": "createAssignment", "args": {"title": "A", "topic": "REST API", "maxMemoryMb": 512}}]
        self.assertTrue(truth.check_writes(self.EXPECTED, proposed)["args_ok"])

    def test_missing_second_write(self):
        proposed = [{"tool": "createAssignment", "args": {"title": "A", "topic": "REST API", "maxMemoryMb": 512}}]
        r = truth.check_writes(self.EXPECTED, proposed)
        self.assertFalse(r["args_ok"])
        self.assertEqual(r["matched"], 1)

    def test_wrong_argument_reported(self):
        proposed = [{"tool": "createAssignment", "args": {"title": "A", "topic": "REST", "maxMemoryMb": 256}},
                    {"tool": "createAssignment", "args": {"title": "B"}}]
        r = truth.check_writes(self.EXPECTED, proposed)
        self.assertIn("maxMemoryMb", r["problems"][0])


class TaskOutcomeTest(unittest.TestCase):
    def test_failed_confirmed_write_fails_task(self):
        verdict = {"final_text": "Không thể hoàn tất", "verify": {"ok": True, "problems": []},
                   "tool_calls": [{"name": "updateAssignment", "status": "failed", "item_id": "tool-confirm-1"}]}
        case = {"expect": {"confirm": True, "verify": {"assignments": []}}}
        checks_chat.attach_task_outcome(verdict, case, domain=None, variables={})
        self.assertFalse(verdict["task_complete"])
        self.assertEqual(verdict["confirmed_failed"], ["updateAssignment"])


if __name__ == "__main__":
    unittest.main()

"""Truy vấn ai_db. Mặc định chỉ đọc; thao tác xóa cache tách riêng và có xác nhận."""
from __future__ import annotations

import json

from .config import Config


def _connect(url: str, read_only: bool = True):
    import psycopg  # nhập muộn để các lệnh không cần DB (report, selftest) vẫn chạy được
    from psycopg.rows import dict_row

    conn = psycopg.connect(url, row_factory=dict_row, autocommit=True)
    if read_only:
        conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    return conn


def _json(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


class AiDb:
    def __init__(self, cfg: Config):
        if not cfg.ai_db_url:
            raise SystemExit("Thiếu AI_DB_URL (tài khoản chỉ đọc của ai_db).")
        self.cfg = cfg
        self.conn = _connect(cfg.ai_db_url)

    def run(self, run_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT id, status, error_code, usage_json, caller_roles, created_at, started_at, finished_at "
            "FROM ai_run WHERE id = %s", (run_id,)).fetchone()
        if row:
            row["usage_json"] = _json(row["usage_json"])
        return row

    def events(self, run_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT sequence, type, payload_json, created_at FROM ai_run_event WHERE run_id = %s ORDER BY sequence",
            (run_id,)).fetchall()
        for row in rows:
            row["payload"] = _json(row.pop("payload_json")) or {}
        return rows

    def pending_actions(self, run_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, type, status, options_json, question_json, created_at FROM ai_pending_action WHERE run_id = %s",
            (run_id,)).fetchall()
        for row in rows:
            row["options_json"] = _json(row["options_json"])
            row["question_json"] = _json(row.get("question_json"))
        return rows

    def explanation(self, submission_id: str) -> dict | None:
        return self.conn.execute(
            "SELECT id, student_id, model_name, prompt_tokens, completion_tokens, created_at "
            "FROM ai_explanations WHERE submission_id = %s AND category = 'FULL_ANALYSIS' "
            "ORDER BY created_at DESC LIMIT 1", (submission_id,)).fetchone()


def reset_explanation_cache(cfg: Config, submission_ids: list[str]) -> int:
    """Xóa cache giải thích của đúng các bài nộp trong bộ dữ liệu để mô hình sinh lại."""
    if not cfg.ai_db_write_url or not cfg.reset_confirmed:
        raise SystemExit("--fresh cần AI_DB_WRITE_URL và RESET_CONFIRM=I_UNDERSTAND_DELETES_TEST_EXPLANATIONS.")
    if not submission_ids:
        return 0
    with _connect(cfg.ai_db_write_url, read_only=False) as conn:
        cur = conn.execute(
            "DELETE FROM ai_explanations WHERE category = 'FULL_ANALYSIS' AND submission_id = ANY(%s::uuid[])",
            (submission_ids,))
        return cur.rowcount

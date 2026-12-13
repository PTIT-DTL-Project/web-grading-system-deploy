"""Gọi API của hệ thống qua API Gateway, mỗi vai một phiên đăng nhập riêng."""
from __future__ import annotations

import base64
import json
import time
import uuid
from dataclasses import dataclass, field

import requests

from .config import Config

TERMINAL_RUN_STATUSES = {"SUCCEEDED", "FAILED", "CANCELLED", "LIMIT_REACHED", "WAITING_USER", "WAITING_APPROVAL"}


def _jwt_claims(token: str) -> dict:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except Exception:
        return {}


def _unwrap(body):
    """result-service bọc dữ liệu trong {status, message, data}; ai-assistant trả thẳng."""
    if isinstance(body, dict) and "data" in body and ("status" in body or "message" in body):
        return body["data"]
    return body


@dataclass
class Session:
    role: str
    access_token: str
    refresh_token: str = ""
    user_id: str = ""
    http: requests.Session = field(default_factory=requests.Session)


class GatewayClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        raw = json.loads(cfg.tokens_file.read_text(encoding="utf-8"))
        self.sessions: dict[str, Session] = {}
        for role, entry in raw.items():
            if isinstance(entry, str):
                entry = {"access_token": entry}
            token = entry["access_token"].strip()
            self.sessions[role] = Session(role, token, entry.get("refresh_token", "").strip(),
                                          _jwt_claims(token).get("sub", ""))

    # ---- HTTP cơ bản ---------------------------------------------------------

    def user_id(self, role: str) -> str:
        return self.sessions[role].user_id

    def _refresh(self, s: Session) -> bool:
        if not s.refresh_token:
            return False
        url = self.cfg.keycloak_token_url or (_jwt_claims(s.access_token).get("iss", "").rstrip("/")
                                              + "/protocol/openid-connect/token")
        r = requests.post(url, data={"grant_type": "refresh_token", "client_id": self.cfg.keycloak_client_id,
                                     "refresh_token": s.refresh_token}, timeout=15)
        if r.status_code != 200:
            return False
        body = r.json()
        s.access_token = body["access_token"]
        s.refresh_token = body.get("refresh_token", s.refresh_token)
        return True

    def request(self, role: str, method: str, path: str, **kwargs) -> requests.Response:
        s = self.sessions[role]
        kwargs.setdefault("timeout", 120)
        for attempt in range(2):
            headers = {"Authorization": f"Bearer {s.access_token}", **kwargs.pop("headers", {})}
            r = s.http.request(method, self.cfg.base_url + path, headers=headers, **kwargs)
            if r.status_code == 401 and attempt == 0 and self._refresh(s):
                continue
            return r
        return r

    def json(self, role: str, method: str, path: str, **kwargs):
        r = self.request(role, method, path, **kwargs)
        r.raise_for_status()
        return _unwrap(r.json()) if r.content else None

    # ---- Kết quả chấm (đáp án đúng để đối chiếu) ------------------------------

    def grading_results(self, submission_id: str, role: str = "lecturer") -> list[dict]:
        """Giảng viên nhận đủ expectedValue, stack trace...; đây là dữ liệu gốc mô hình được thấy."""
        return self.json(role, "GET", f"/api/v1/results/{submission_id}") or []

    # ---- Giải thích kết quả chấm ----------------------------------------------

    def explain_as_student(self, submission_id: str) -> tuple[int, dict | None, float]:
        return self._timed("student", "POST", f"/api/v1/ai/submissions/{submission_id}/explain")

    def read_explanation_as_student(self, submission_id: str) -> tuple[int, dict | None, float]:
        return self._timed("student", "GET", f"/api/v1/ai/submissions/{submission_id}/explain")

    def explain_as_lecturer(self, assignment_id: str, submission_id: str) -> tuple[int, dict | None, float]:
        return self._timed("lecturer", "POST",
                           f"/api/v1/ai/assignments/{assignment_id}/submissions/{submission_id}/explain")

    def _timed(self, role, method, path):
        started = time.perf_counter()
        r = self.request(role, method, path, timeout=300)
        elapsed_ms = (time.perf_counter() - started) * 1000
        body = None
        if r.content:
            try:
                body = _unwrap(r.json())
            except ValueError:
                body = {"raw": r.text[:500]}
        return r.status_code, body, elapsed_ms

    # ---- Hội thoại -----------------------------------------------------------

    def create_conversation(self, role: str, title: str) -> str:
        return self.json(role, "POST", "/api/v1/ai/conversations", json={"title": title})["id"]

    def send_message(self, role: str, conversation_id: str, text: str) -> dict:
        return self.json(role, "POST", f"/api/v1/ai/conversations/{conversation_id}/messages",
                         json={"text": text, "clientMessageId": f"eval-{uuid.uuid4()}"})

    def wait_run(self, role: str, run_id: str) -> dict:
        deadline = time.monotonic() + self.cfg.run_timeout
        run = {}
        while time.monotonic() < deadline:
            run = self.json(role, "GET", f"/api/v1/ai/runs/{run_id}")
            if run.get("status") in TERMINAL_RUN_STATUSES:
                return run
            time.sleep(self.cfg.poll_interval)
        run["status"] = run.get("status", "UNKNOWN") + "_TIMEOUT"
        return run

    def messages(self, role: str, conversation_id: str) -> list[dict]:
        page = self.json(role, "GET", f"/api/v1/ai/conversations/{conversation_id}/messages",
                         params={"page": 0, "size": 200})
        return page.get("content", []) if isinstance(page, dict) else (page or [])

    def pending_actions(self, role: str, conversation_id: str) -> list[dict]:
        return self.json(role, "GET", f"/api/v1/ai/pending-actions/conversation/{conversation_id}") or []

    def reject_pending(self, role: str, action_id: str) -> None:
        self.request(role, "POST", f"/api/v1/ai/pending-actions/{action_id}/reject")

    def delete_conversation(self, role: str, conversation_id: str) -> None:
        self.request(role, "DELETE", f"/api/v1/ai/conversations/{conversation_id}")

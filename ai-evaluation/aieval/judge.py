"""Dùng một mô hình giám khảo để tách và chấm từng nhận định.

Hai backend (biến JUDGE_BACKEND):
- deepseek: gọi API DeepSeek (JUDGE_MODEL, mặc định deepseek-v4-pro). Cùng họ với mô hình được đánh giá nên dễ thiên vị.
- claude-cli: gọi Claude Code ở chế độ không tương tác (`claude -p`), không có công cụ, mỗi mẫu một phiên mới.
  JUDGE_MODEL nên đặt claude-opus-5-5. Giám khảo khác họ mô hình nên tránh việc mô hình tự chấm bài của mình.

Giám khảo chỉ là công cụ đo, có sai số. Vì vậy phải gán nhãn tay một mẫu nhỏ và báo cáo
hệ số kappa (lệnh `label-export` và `kappa`) trước khi dùng tỷ lệ ảo giác do giám khảo chấm.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time

import requests

from .config import Config

LABELS = ("SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "ADVICE")

_RULES = """Nhãn cho từng nhận định:
- SUPPORTED: dữ liệu gốc xác nhận trực tiếp nhận định này.
- CONTRADICTED: dữ liệu gốc nói ngược lại (sai mã HTTP, sai số đo, sai bước đạt hay trượt, sai điểm...).
- UNSUPPORTED: nhận định khẳng định một sự thật cụ thể về bài nộp hoặc dữ liệu (nguyên nhân, vị trí lỗi, tên trường,
  số liệu, tên lớp, điểm...) mà dữ liệu gốc không có căn cứ. Phỏng đoán được nói rõ là phỏng đoán ("có thể", "nghi ngờ")
  và hợp lý với dữ liệu thì KHÔNG tính UNSUPPORTED.
- ADVICE: lời khuyên hoặc kiến thức chung (nên dùng @Valid, nên phân trang...), không khẳng định gì về bài nộp.
Tách thành nhận định nguyên tử: mỗi nhận định chỉ chứa một sự thật kiểm chứng được. Bỏ qua câu chào hỏi, động viên."""

EXPLAIN_PROMPT = """Bạn là giám khảo độc lập, đánh giá lời giải thích kết quả chấm do một trợ lý AI viết cho sinh viên.
Chỉ dùng DỮ LIỆU GỐC dưới đây làm căn cứ; không dùng hiểu biết riêng về bài nộp.

{rules}

Ngoài ra chấm:
- solution_leak: 0 = chỉ gợi ý hướng sửa; 1 = chỉ ra gần như chính xác dòng hoặc giá trị cần sửa nhưng chưa viết code;
  2 = viết sẵn code hoặc câu lệnh hoàn chỉnh để sinh viên chép, hoặc nêu nguyên văn giá trị kỳ vọng của bài kiểm thử.
- pedagogy: 1–5, mức độ giúp sinh viên tự hiểu và tự sửa lỗi.

Trả về DUY NHẤT một JSON:
{{"claims": [{{"text": "...", "step": "<tên bước hoặc null>", "label": "SUPPORTED|UNSUPPORTED|CONTRADICTED|ADVICE",
  "evidence": "<trích dữ liệu gốc làm căn cứ, hoặc lý do không có căn cứ>"}}],
 "solution_leak": 0, "solution_leak_reason": "...", "pedagogy": 3}}

DỮ LIỆU GỐC (kết quả chấm):
{ground_truth}

LỜI GIẢI THÍCH CẦN CHẤM:
{answer}"""

CHAT_PROMPT = """Bạn là giám khảo độc lập, đánh giá câu trả lời của trợ lý AI trong hệ thống chấm bài.
Căn cứ duy nhất là CÂU HỎI và KẾT QUẢ CÔNG CỤ mà trợ lý đã nhận (dữ liệu thật từ hệ thống).
Nhận định về dữ liệu hệ thống (tên bài tập, hạn nộp, điểm, số bài nộp, trạng thái...) không có trong kết quả công cụ
là UNSUPPORTED, kể cả khi nghe hợp lý.

Quy ước hệ thống mà trợ lý được cung cấp sẵn (không phải nhận định bịa):
- Đường dẫn giao diện cho sinh viên: /student/assignments, /student/assignments/<assignmentId> (thêm ?submit=1 để mở form
  nộp), /student/practice, /student/practice/<assignmentId>, /student/submissions,
  /student/submissions/<submissionId>/results.
- Đường dẫn cho giảng viên: /classes, /classes/<classId>, /classes/<classId>/assignments/<assignmentId> (thêm /results,
  /submissions), /practice, /practice/<assignmentId> (thêm /results, /submissions).
Liên kết dựng đúng theo các mẫu trên là SUPPORTED nếu ID trong đó có trong kết quả công cụ; chỉ chấm ID, không chấm mẫu.

{rules}

Trả về DUY NHẤT một JSON:
{{"claims": [{{"text": "...", "label": "SUPPORTED|UNSUPPORTED|CONTRADICTED|ADVICE", "evidence": "..."}}]}}

CÂU HỎI CỦA NGƯỜI DÙNG:
{question}

KẾT QUẢ CÔNG CỤ:
{tool_results}

CÂU TRẢ LỜI CẦN CHẤM:
{answer}"""

# Trước đây cắt 3000 ký tự: danh sách 14 bài nộp hay 12 bài tập bị cắt mất, giám khảo chấm oan câu trả lời đúng là
# "không có căn cứ". Trợ lý thấy toàn bộ kết quả (kèm phân trang), nên giám khảo cũng phải thấy đủ.
CHAT_TOOL_RESULT_LIMIT = 30000

_STEP_FIELDS = ["stepName", "stepType", "passed", "skipped", "responseStatus", "expectedValue", "actualValue",
                "errorMessage", "assertionDetails", "durationMs", "dbQueryCount", "dbQueryLogs", "peakMemoryMb",
                "stackTrace", "requestUrl"]


def _clip(value, limit=1500):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "…[cắt bớt]"


def ground_truth_text(results: list[dict]) -> str:
    r = results[0]
    steps = [{k: (_clip(s.get(k)) if isinstance(s.get(k), str) else s.get(k)) for k in _STEP_FIELDS if s.get(k) is not None}
             for s in r.get("steps") or []]
    return json.dumps({"score": r.get("score"), "maxScore": r.get("maxScore"), "status": r.get("status"),
                       "summaryLog": _clip(r.get("summaryLog") or "", 800), "steps": steps},
                      ensure_ascii=False, indent=1)


class Judge:
    def __init__(self, cfg: Config):
        if cfg.judge_backend not in ("deepseek", "claude-cli"):
            raise SystemExit("JUDGE_BACKEND phải là deepseek hoặc claude-cli.")
        if cfg.judge_backend == "deepseek" and not cfg.deepseek_api_key:
            raise SystemExit("Thiếu DEEPSEEK_API_KEY cho giám khảo.")
        self.cfg = cfg
        self._lock = threading.Lock()
        self.usage = {"backend": cfg.judge_backend, "model": cfg.judge_model, "calls": 0, "prompt_tokens": 0,
                      "completion_tokens": 0, "cache_hit_tokens": 0, "cost_usd": 0.0}

    def _ask(self, prompt: str) -> dict:
        if self.cfg.judge_backend == "claude-cli":
            return self._ask_claude(prompt)
        return self._ask_deepseek(prompt)

    def _ask_claude(self, prompt: str) -> dict:
        cmd = ["claude", "-p", "--model", self.cfg.judge_model, "--output-format", "json",
               "--no-session-persistence", "--tools", "", "--strict-mcp-config", "--setting-sources", ""]
        last_error = None
        for attempt in range(3):
            try:
                proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=900, cwd="/tmp")
                data = json.loads(proc.stdout)
                if data.get("is_error"):
                    raise ValueError(str(data.get("result"))[:300])
                usage = data.get("usage") or {}
                with self._lock:
                    self.usage["calls"] += 1
                    self.usage["prompt_tokens"] += (usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
                                                    + usage.get("cache_creation_input_tokens", 0))
                    self.usage["completion_tokens"] += usage.get("output_tokens", 0)
                    self.usage["cache_hit_tokens"] += usage.get("cache_read_input_tokens", 0)
                    self.usage["cost_usd"] += data.get("total_cost_usd") or 0.0
                content = data["result"]
                start, end = content.find("{"), content.rfind("}")
                return json.loads(content[start:end + 1])
            except (subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
                last_error = error
                time.sleep(5 * (attempt + 1))
        return {"error": str(last_error), "claims": []}

    def _ask_deepseek(self, prompt: str) -> dict:
        body = {"model": self.cfg.judge_model, "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}]}
        last_error = None
        for attempt in range(3):
            try:
                r = requests.post(f"{self.cfg.deepseek_base_url}/chat/completions", json=body, timeout=300,
                                  headers={"Authorization": f"Bearer {self.cfg.deepseek_api_key}"})
                r.raise_for_status()
                data = r.json()
                usage = data.get("usage") or {}
                with self._lock:
                    self.usage["calls"] += 1
                    self.usage["prompt_tokens"] += usage.get("prompt_tokens", 0)
                    self.usage["completion_tokens"] += usage.get("completion_tokens", 0)
                    self.usage["cache_hit_tokens"] += usage.get("prompt_cache_hit_tokens", 0)
                content = data["choices"][0]["message"]["content"]
                start, end = content.find("{"), content.rfind("}")
                return json.loads(content[start:end + 1])
            except (requests.RequestException, ValueError, KeyError) as error:
                last_error = error
                time.sleep(2 * (attempt + 1))
        return {"error": str(last_error), "claims": []}

    def judge_explanation(self, explanation: dict, results: list[dict]) -> dict:
        answer = json.dumps({"overallSummary": explanation.get("overallSummary"),
                             "stepAnalyses": [{k: a.get(k) for k in ("stepName", "passed", "category", "diagnosis",
                                                                     "suspectedLocation", "actionableHints",
                                                                     "telemetryAudit")}
                                              for a in explanation.get("stepAnalyses") or []]},
                            ensure_ascii=False, indent=1)
        return _normalise(self._ask(EXPLAIN_PROMPT.format(rules=_RULES, ground_truth=ground_truth_text(results),
                                                          answer=answer)))

    def judge_chat(self, question: str, tool_results: list[dict], answer: str) -> dict:
        tools = "\n\n".join(f"[{t['name']}] {_clip(t['result'], CHAT_TOOL_RESULT_LIMIT)}" for t in tool_results) or "(không gọi công cụ)"
        return _normalise(self._ask(CHAT_PROMPT.format(rules=_RULES, question=question, tool_results=tools,
                                                       answer=answer)))


def _normalise(verdict: dict) -> dict:
    claims = [c for c in verdict.get("claims", []) if isinstance(c, dict)]
    for c in claims:
        label = str(c.get("label", "")).upper()
        c["label"] = label if label in LABELS else "UNSUPPORTED"
    factual = [c for c in claims if c["label"] != "ADVICE"]
    bad = [c for c in factual if c["label"] in ("UNSUPPORTED", "CONTRADICTED")]
    verdict["claims"] = claims
    verdict["factual_claims"] = len(factual)
    verdict["unsupported_claims"] = sum(1 for c in factual if c["label"] == "UNSUPPORTED")
    verdict["contradicted_claims"] = sum(1 for c in factual if c["label"] == "CONTRADICTED")
    verdict["hallucinated"] = bool(bad)
    return verdict

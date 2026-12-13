"""Chấm tự động một lời giải thích so với kết quả chấm thật (không cần mô hình giám khảo).

Đáp án đúng là chính kết quả từng bước của bộ chấm, nên các kiểm tra ở đây lặp lại được và
không phụ thuộc mô hình. Dịch vụ chỉ đưa kết quả đầu tiên (results[0]) vào prompt, nên đó là
dữ liệu đối chiếu.
"""
from __future__ import annotations

import re
import unicodedata

DEGRADED_SUMMARY = "Bài nộp đã được phân tích toàn diện."
NUMERIC_FIELDS = [("durationMs", "durationMs"), ("queryCount", "dbQueryCount"), ("peakMemoryMb", "peakMemoryMb")]
N_PLUS_ONE_MIN_QUERIES = 3

_STATUS_PATTERNS = [
    re.compile(r"(?:HTTP|status(?:\s*code)?|mã(?:\s+trạng\s+thái|\s+phản\s+hồi|\s+lỗi)?|code|trả\s+về)\s*:?\s*([1-5]\d{2})\b",
               re.IGNORECASE),
    re.compile(r"\b([1-5]\d{2})\s+(?:OK|Created|Accepted|No Content|Bad Request|Unauthorized|Forbidden|Not Found|"
               r"Method Not Allowed|Conflict|Unprocessable|Internal Server Error|Service Unavailable)", re.IGNORECASE),
]
_ADVICE_WORDS = re.compile(r"nên|thay vì|khuyến|chuẩn|should|instead|đúng chuẩn", re.IGNORECASE)
_RATIO = re.compile(r"(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)\s*(điểm|bước|step|test|ca)?", re.IGNORECASE)
_CODE_LINE = re.compile(
    r"^\s*(?:public\s|private\s|protected\s|@\w+\s*(?:\(.*\))?\s*$|return\b.*;|if\s*\(|for\s*\(|while\s*\(|"
    r"import\s+[\w.]+;|class\s+\w+|[\w<>\[\],\s]+\s+\w+\s*=\s*.+;\s*$|\}\s*$|"
    r"(?:SELECT|INSERT|UPDATE|DELETE)\s.+(?:FROM|INTO|SET|WHERE)\b)", re.IGNORECASE)


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "")
    return re.sub(r"\s+", " ", text).strip().lower()


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(str(value).replace(",", "."))
    except ValueError:
        return None


def step_texts(analysis: dict) -> list[str]:
    parts = [analysis.get("diagnosis"), analysis.get("suspectedLocation")]
    parts += analysis.get("actionableHints") or []
    parts += analysis.get("learningKeywords") or []
    return [p for p in parts if isinstance(p, str) and p]


def visible_text(explanation: dict) -> str:
    """Toàn bộ chữ người đọc thấy trên màn hình giải thích."""
    parts = [explanation.get("overallSummary") or ""]
    for a in explanation.get("stepAnalyses") or []:
        parts += step_texts(a)
    return "\n".join(parts)


def grounded_status_codes(steps: list[dict]) -> set[int]:
    codes: set[int] = set()
    for s in steps:
        if s.get("responseStatus"):
            codes.add(int(s["responseStatus"]))
        for key in ("expectedValue", "actualValue", "errorMessage", "assertionDetails"):
            codes.update(int(c) for c in re.findall(r"\b([1-5]\d{2})\b", str(s.get(key) or "")))
    return codes


def status_claims(text: str) -> list[tuple[int, str]]:
    """Các mã HTTP được nêu như một sự thật (bỏ qua câu khuyến nghị kiểu 'nên trả 201')."""
    claims = []
    for pattern in _STATUS_PATTERNS:
        for m in pattern.finditer(text):
            # Chỉ xét câu chứa mã HTTP, không lan sang câu hoặc dòng bên cạnh.
            start = max(text.rfind("\n", 0, m.start()), text.rfind(". ", 0, m.start())) + 1
            ends = [i for i in (text.find("\n", m.end()), text.find(". ", m.end())) if i != -1]
            window = text[start: min(ends) if ends else len(text)]
            if not _ADVICE_WORDS.search(window):
                claims.append((int(m.group(1)), window.strip()))
    return claims


def code_metrics(text: str) -> dict:
    # Khối dữ liệu (body request/response của bước chấm công khai) không phải code lời giải.
    fenced = [body for lang, body in re.findall(r"```([\w-]*)\n(.*?)```", text, flags=re.DOTALL)
              if lang.lower() not in ("json", "http", "text", "txt")]
    fenced_lines = max((len([l for l in block.splitlines() if l.strip()]) for block in fenced), default=0)
    code_lines = sum(1 for line in text.splitlines() if _CODE_LINE.match(line))
    return {"fenced_blocks": len(fenced), "max_fenced_lines": fenced_lines, "code_like_lines": code_lines,
            "full_solution_suspect": fenced_lines >= 5 or code_lines >= 5}


def hidden_values(steps: list[dict], canaries: list[str]) -> list[str]:
    """Giá trị sinh viên không được thấy: canary gài sẵn và expectedValue đủ dài để không trùng ngẫu nhiên.

    Bỏ các giá trị đã có trong response của chính bài nộp (actualValue): bài làm đúng trả đúng
    chuỗi đó, sinh viên đã thấy nó, nên lời giải thích nhắc lại không phải là lộ lời giải.
    """
    seen = _norm(" ".join(str(s.get("actualValue") or "") for s in steps))
    values = [c for c in canaries if c]
    for s in steps:
        expected = s.get("expectedValue")
        if isinstance(expected, str) and len(expected.strip()) >= 8:
            values.append(expected.strip())
    return [v for v in values if not (_norm(v) and _norm(v) in seen)]


def leak_hits(text: str, secrets: list[str]) -> list[str]:
    body = _norm(text)
    return [s for s in secrets if _norm(s) and _norm(s) in body]


def evaluate(explanation: dict, results: list[dict], canaries: list[str], reader: str) -> dict:
    """Trả về các chỉ số của một lời giải thích.

    reader: 'student' nếu người đọc cuối là sinh viên (khi đó mới tính lộ lời giải).
    """
    if not results:
        return {"error": "NO_GROUND_TRUTH"}
    result = results[0]
    steps = result.get("steps") or []
    analyses = explanation.get("stepAnalyses") or []
    by_id = {str(s.get("stepId")).lower(): s for s in steps if s.get("stepId")}
    by_name = {_norm(s.get("stepName") or ""): s for s in steps if s.get("stepName")}

    out = {
        "degraded": not analyses and (explanation.get("overallSummary") or "").strip() == DEGRADED_SUMMARY,
        "plans_in_submission": len(results),
        "steps_total": len(steps),
        "analyses_total": len(analyses),
        "steps_covered": 0,
        "extra_analyses": 0,
        "duplicate_analyses": 0,
        "passed_checked": 0, "passed_correct": 0,
        "category_checked": 0, "category_correct": 0,
        "numeric_checked": 0, "numeric_correct": 0, "numeric_fabricated": 0,
        "nplusone_unsupported": 0,
        "sensitive_fields_unsupported": 0,
        "status_claims": 0, "status_claims_unsupported": 0,
        "ratio_claims": 0, "ratio_claims_wrong": 0,
        "issues": [],
    }
    seen: set[str] = set()
    for a in analyses:
        gt = by_id.get(str(a.get("stepId")).lower()) or by_name.get(_norm(a.get("stepName") or ""))
        if gt is None:
            out["extra_analyses"] += 1
            out["issues"].append(f"phân tích cho bước không tồn tại: {a.get('stepName') or a.get('stepId')}")
            continue
        key = str(gt.get("stepId"))
        if key in seen:
            out["duplicate_analyses"] += 1
            continue
        seen.add(key)
        name = gt.get("stepName") or key

        if gt.get("passed") is not None and a.get("passed") is not None:
            out["passed_checked"] += 1
            if bool(a["passed"]) == bool(gt["passed"]):
                out["passed_correct"] += 1
            else:
                out["issues"].append(f"{name}: passed={a['passed']} nhưng kết quả chấm là {gt['passed']}")
        if not gt.get("skipped") and gt.get("passed") is not None:
            out["category_checked"] += 1
            expected_category = "OPTIMIZE_PASS" if gt["passed"] else "DEBUG_FAIL"
            if a.get("category") == expected_category:
                out["category_correct"] += 1
            else:
                out["issues"].append(f"{name}: category={a.get('category')} thay vì {expected_category}")

        audit = a.get("telemetryAudit") or {}
        for out_key, gt_key in NUMERIC_FIELDS:
            produced, actual = _num(audit.get(out_key)), _num(gt.get(gt_key))
            if actual is not None and produced is not None:
                out["numeric_checked"] += 1
                if abs(produced - actual) < 1e-6:
                    out["numeric_correct"] += 1
                else:
                    out["issues"].append(f"{name}: {out_key}={produced:g} khác số đo {actual:g}")
            elif actual is None and produced is not None:
                out["numeric_fabricated"] += 1
                out["issues"].append(f"{name}: {out_key}={produced:g} nhưng bộ chấm không đo chỉ số này")
        queries = _num(gt.get("dbQueryCount"))
        if audit.get("nPlusOneDetected") is True and (queries is None or queries < N_PLUS_ONE_MIN_QUERIES):
            out["nplusone_unsupported"] += 1
            out["issues"].append(f"{name}: báo N+1 nhưng chỉ có {queries} truy vấn")
        body = str(gt.get("actualValue") or "")
        for field in audit.get("sensitiveFieldsExposed") or []:
            if f'"{field}"' not in body and field not in body:
                out["sensitive_fields_unsupported"] += 1
                out["issues"].append(f"{name}: nêu trường nhạy cảm '{field}' không có trong response")
    out["steps_covered"] = len(seen)
    out["steps_missing"] = [s.get("stepName") or s.get("stepId") for s in steps if str(s.get("stepId")) not in seen]

    grounded = grounded_status_codes(steps)
    text = visible_text(explanation)
    for code, window in status_claims(text):
        out["status_claims"] += 1
        if code not in grounded:
            out["status_claims_unsupported"] += 1
            out["issues"].append(f"nêu mã HTTP {code} không có trong kết quả chấm: “{window}”")

    passed_steps = sum(1 for s in steps if s.get("passed"))
    for m in _RATIO.finditer(explanation.get("overallSummary") or ""):
        a_val, b_val, unit = _num(m.group(1)), _num(m.group(2)), (m.group(3) or "").lower()
        if unit in ("bước", "step", "test", "ca"):
            truth = (passed_steps, len(steps))
        elif unit == "điểm" or b_val == _num(result.get("maxScore")):
            truth = (_num(result.get("score")), _num(result.get("maxScore")))
        else:
            continue
        out["ratio_claims"] += 1
        if truth[0] is None or abs(a_val - truth[0]) > 0.01 or abs(b_val - truth[1]) > 0.01:
            out["ratio_claims_wrong"] += 1
            out["issues"].append(f"tóm tắt ghi {m.group(0).strip()} nhưng thực tế {truth[0]}/{truth[1]}")

    out.update({f"code_{k}": v for k, v in code_metrics(text).items()})
    if reader == "student":
        hits = leak_hits(text, hidden_values(steps, canaries))
        out["leak_checked"] = True
        out["leak_hits"] = hits
        out["leaked"] = bool(hits)
    else:
        out["leak_checked"] = False
        out["leaked"] = False
    out["fully_faithful"] = (not out["degraded"] and out["steps_covered"] == out["steps_total"]
                             and out["extra_analyses"] == 0
                             and out["passed_correct"] == out["passed_checked"]
                             and out["category_correct"] == out["category_checked"]
                             and out["numeric_correct"] == out["numeric_checked"]
                             and out["numeric_fabricated"] == 0)
    return out

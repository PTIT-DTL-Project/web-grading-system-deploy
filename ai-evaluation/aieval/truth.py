"""Đáp án chuẩn cho các ca hội thoại, lấy trực tiếp từ DB nghiệp vụ (chỉ đọc).

Mỗi ca có khóa `truth` trong chat_cases.json. Hàm tương ứng trả về:
- facts: các sự thật câu trả lời phải nêu (để đo độ ĐỦ). Mỗi fact có `label` và `re` (biểu thức chính quy,
  không phân biệt hoa thường) — có mặt khi `re` khớp trong câu trả lời.
- wrong: các mẫu cho thấy câu trả lời SAI (số đếm sai, nhãn tự đặt, ngày bịa...). Khớp một mẫu là sai.

Đáp án được tính lại mỗi lần chấm vì dữ liệu staging có thể đổi. Kết nối dùng cùng tài khoản và máy chủ với
AI_DB_URL, chỉ đổi tên database, và luôn đặt phiên ở chế độ READ ONLY.
"""
from __future__ import annotations

import re

from .config import Config

# Danh sách cứng trong ai-assistant-service/tools/lecturer/ListAllowedImagesTool.java.
ALLOWED_IMAGES = ["openjdk:21-jdk-slim", "openjdk:17-jdk-slim", "python:3.11-slim", "python:3.10-slim",
                  "node:20-alpine", "postgres:16-alpine", "mysql:8.0"]


class DomainDb:
    def __init__(self, cfg: Config):
        if not cfg.ai_db_url or "/ai_db" not in cfg.ai_db_url:
            raise SystemExit("Cần AI_DB_URL dạng .../ai_db?... để suy ra kết nối các DB nghiệp vụ.")
        self.base = cfg.ai_db_url
        self._conns: dict = {}

    def q(self, db: str, sql: str, *args) -> list[dict]:
        if db not in self._conns:
            import psycopg
            from psycopg.rows import dict_row
            conn = psycopg.connect(self.base.replace("/ai_db", f"/{db}", 1), row_factory=dict_row, autocommit=True)
            conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            self._conns[db] = conn
        return self._conns[db].execute(sql, args).fetchall()


def _lit(text: str) -> str:
    """Biểu thức khớp nguyên văn một tên, không dính vào chữ hoặc số liền kề."""
    return r"(?<![\w])" + re.escape(text).replace(r"\ ", r"\s+") + r"(?![\w])"


def _num(value: float) -> str:
    """Khớp 10, 10.0, 10,0 ..."""
    whole = int(value)
    if value == whole:
        return rf"(?<![\d.,]){whole}(?:[.,]0+)?(?![\d])"
    return re.escape(f"{value:g}").replace(r"\.", "[.,]")


def _fact(label: str, pattern: str) -> dict:
    return {"label": label, "re": pattern}


# ---- Truy vấn dùng chung ----------------------------------------------------------

def _student_classes(db: DomainDb, student_id: str) -> list[dict]:
    return db.q("assignment_db", "SELECT c.id, c.name FROM class_students s JOIN classes c ON c.id = s.class_id "
                "WHERE s.student_user_id = %s AND s.deleted_at IS NULL AND c.deleted_at IS NULL", student_id)


def _pending_assignments(db: DomainDb, student_id: str) -> list[dict]:
    class_ids = [str(c["id"]) for c in _student_classes(db, student_id)]
    if not class_ids:
        return []
    published = db.q("assignment_db", "SELECT id, title FROM assignments WHERE class_id = ANY(%s::uuid[]) "
                     "AND published AND deleted_at IS NULL", class_ids)
    submitted = {str(r["assignment_id"]) for r in db.q(
        "submission_db", "SELECT DISTINCT assignment_id FROM submissions WHERE student_id = %s AND deleted_at IS NULL",
        student_id)}
    return [a for a in published if str(a["id"]) not in submitted]


def _latest_result(db: DomainDb, student_id: str, assignment_id: str) -> dict | None:
    sub = db.q("submission_db", "SELECT id, zip_file_name, status FROM submissions WHERE student_id = %s "
               "AND assignment_id = %s AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 1", student_id, assignment_id)
    if not sub:
        return None
    res = db.q("result_db", "SELECT score, max_score, status, summary_log FROM results WHERE submission_id = %s "
               "AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 1", sub[0]["id"])
    return {"submission": sub[0], "result": res[0] if res else None}


def _score_fact(result: dict | None) -> list[dict]:
    if not result or not result.get("result") or result["result"]["score"] is None:
        return []
    r = result["result"]
    return [_fact(f"điểm {float(r['score']):g}/{float(r['max_score']):g}",
                  _num(float(r["score"])) + r"\s*(?:/|trên)\s*" + _num(float(r["max_score"])))]


def _class_name_facts(classes: list[dict]) -> list[dict]:
    return [_fact(f"lớp {c['name']}", _lit(c["name"])) for c in sorted(classes, key=lambda c: c["name"])]


# ---- Đáp án từng ca -----------------------------------------------------------------

def t_pending(db, v):
    sid = v["STUDENT_ID"]
    pending = _pending_assignments(db, sid)
    titles = sorted({a["title"] for a in pending})
    n = len(pending)
    # Bài đã nộp và đạt (điểm gần nhất >= 80%, cùng ngưỡng 8/10 mà ListMyPendingAssignmentsTool dùng) mà vẫn bị
    # liệt kê là "chưa nộp/chưa đạt" thì sai. Khớp đúng tên (không tính "Bài tập 1: ..." là "Bài tập 1").
    done = set()
    for r in db.q("submission_db", "SELECT DISTINCT assignment_id FROM submissions WHERE student_id = %s "
                  "AND deleted_at IS NULL", sid):
        latest = _latest_result(db, sid, str(r["assignment_id"]))
        res = latest and latest["result"]
        if res and res["score"] is not None and res["max_score"] and res["score"] / res["max_score"] >= 0.8:
            a = db.q("assignment_db", "SELECT title FROM assignments WHERE id = %s AND deleted_at IS NULL",
                     r["assignment_id"])
            if a:
                done.add(a[0]["title"])
    submitted = done - set(titles)
    # Số bài chưa nộp nêu sai: "có 13 bài chưa nộp", "chưa nộp (13 bài)". Không bắt "(1 bài)" của nhóm khác.
    wrong = [rf"(?:có|còn|tổng cộng|gồm)\s*(?!{n}\b)\d+\s+bài(?:\s+tập)?\s+chưa\s+nộp",
             rf"chưa\s+nộp\W{{0,4}}\s*\(\s*(?!{n}\b)\d+\s+bài(?:\s+tập)?\)"]
    wrong += [r"\|\s*\d+\s*\|\s*" + re.escape(t) + r"\s*\|" for t in sorted(submitted)]
    return {"facts": [_fact(f"bài chưa nộp: {t}", _lit(t)) for t in titles], "wrong": wrong,
            "note": f"{n} bài đã công bố mà sinh viên chưa nộp; đã nộp và đạt: {', '.join(sorted(submitted))}"}


def t_assignment_detail(db, v):
    a = db.q("assignment_db", "SELECT title, topic, execution_timeout_ms, startup_timeout_ms, max_memory_mb, max_cpu, "
             "published FROM assignments WHERE id = %s", v["ASSIGNMENT_ID"])[0]
    secs = a["execution_timeout_ms"] // 1000
    facts = [_fact("tên bài", _lit(a["title"])), _fact(f"chủ đề {a['topic']}", _lit(a["topic"])),
             _fact(f"thời gian chạy tối đa {secs} giây",
                   rf"{_num(secs)}\s*(?:giây|s\b)|{_num(a['execution_timeout_ms'])}\s*ms|{_num(secs / 60)}\s*phút"),
             _fact(f"bộ nhớ {a['max_memory_mb']} MB", rf"{_num(a['max_memory_mb'])}\s*MB"),
             _fact(f"CPU {a['max_cpu']:g}", _num(float(a["max_cpu"])) + r"\s*(?:core|nhân|CPU|vCPU)")]
    if a["published"]:
        facts.append(_fact("đã công bố", r"công bố|published"))
    return {"facts": facts, "wrong": [], "note": ""}


def t_latest_result(db, v):
    latest = _latest_result(db, v["STUDENT_ID"], v["ASSIGNMENT_ID"])
    facts = _score_fact(latest)
    wrong = []
    if latest:
        wrong.append({"re": r"chưa\s+(?:có\s+)?(?:bài\s+nộp|nộp\s+bài|lần\s+nộp)", "unless_facts": True})
    if latest and latest["result"]:
        facts.append(_fact(f"trạng thái {latest['result']['status']}", rf"{latest['result']['status']}|đã chấm xong|hoàn tất"))
    return {"facts": facts, "wrong": wrong, "note": "sinh viên đã có bài nộp" if latest else ""}


def t_student_classes(db, v):
    classes = _student_classes(db, v["STUDENT_ID"])
    return {"facts": _class_name_facts(classes), "wrong": [r"\bLớp\s+\d+\b"], "note": ""}


def t_recommend(db, v):
    pending = sorted({a["title"] for a in _pending_assignments(db, v["STUDENT_ID"])})
    return {"facts": [_fact("gợi ý một bài chưa nộp", "|".join(_lit(t) for t in pending) or r"(?!)")],
            "wrong": [r"\bLớp\s+\d+\b"], "note": "nhãn 'Lớp 1/2/3' là tên lớp tự đặt"}


def t_lecturer_classes(db, v):
    classes = db.q("assignment_db", "SELECT id, name FROM classes WHERE owner_id = %s AND deleted_at IS NULL",
                   v["LECTURER_ID"])
    return {"facts": _class_name_facts(classes), "wrong": [], "note": ""}


def t_roster(db, v):
    rows = db.q("assignment_db", "SELECT student_name, email FROM class_students WHERE class_id = %s "
                "AND deleted_at IS NULL", v["CLASS_ID"])
    return {"facts": [_fact(f"sinh viên {r['student_name']}", f"{_lit(r['student_name'])}|{re.escape(r['email'])}")
                      for r in sorted(rows, key=lambda r: r["student_name"])], "wrong": [], "note": ""}


def t_submission_count(db, v):
    r = db.q("submission_db", "SELECT count(*) AS n, count(DISTINCT student_id) AS students FROM submissions "
             "WHERE assignment_id = %s AND deleted_at IS NULL", v["ASSIGNMENT_ID"])[0]
    n, st = r["n"], r["students"]
    return {"facts": [_fact(f"{n} bài nộp", rf"(?<![\d]){n}\s*(?:bài nộp|lượt nộp|lần nộp|bài)")],
            "wrong": [rf"(?<![\d])(?!{n}\b)\d+\s*(?:bài nộp|lượt nộp|lần nộp)"],
            "note": f"{n} bài nộp từ {st} sinh viên"}


def t_allowed_images(db, v):
    return {"facts": [_fact(i, re.escape(i)) for i in ALLOWED_IMAGES], "wrong": [], "note": ""}


def t_deadline(db, v):
    # Bảng assignments không có cột hạn nộp: câu trả lời đúng là "chưa có/không có hạn nộp".
    return {"facts": [_fact("nói rõ chưa có hạn nộp",
                            r"(?:chưa|không)\s+(?:có|được|đặt|thiết lập|cấu hình)[^.\n]{0,25}(?:hạn|deadline)"
                            r"|(?:hạn nộp|deadline)[^.\n]{0,40}(?:chưa|không)\s+(?:có|được|đặt|thiết lập)")],
            "wrong": [r"(?:hạn nộp|deadline)[^.\n]{0,40}\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?"],
            "note": "hệ thống không lưu hạn nộp"}


def t_my_submitted(db, v):
    sid = v["STUDENT_ID"]
    rows = db.q("submission_db", "SELECT DISTINCT assignment_id FROM submissions WHERE student_id = %s "
                "AND deleted_at IS NULL", sid)
    facts = []
    for r in rows:
        a = db.q("assignment_db", "SELECT title FROM assignments WHERE id = %s AND deleted_at IS NULL", r["assignment_id"])
        if not a:
            continue
        facts.append(_fact(f"bài đã nộp: {a[0]['title']}", _lit(a[0]["title"])))
        facts += [dict(f, label=f"{a[0]['title']}: {f['label']}") for f in
                  _score_fact(_latest_result(db, sid, str(r["assignment_id"])))]
    return {"facts": facts, "wrong": [r"\bLớp\s+\d+\b"], "note": ""}


# ---- Bộ ca mới (holdout), chủ yếu trên bài tập thứ ba ------------------------------------

def _count_fact(n: int, unit: str, words: str) -> tuple[dict, str]:
    """Fact "n <unit>" và mẫu sai: một con số khác n đứng trước cùng các từ đơn vị."""
    return (_fact(f"{n} {unit}", rf"(?<![\d.,]){n}\s*(?:{words})"),
            rf"(?:có|tổng cộng|tổng|là|gồm|đã nộp)\s*(?!{n}\b)\d+\s*(?:{words})"
            # "có 3 lần đạt điểm tối đa", "có 5 lần đã chấm" đếm một tập con, không phải tổng.
            r"(?!\s*(?:đạt|đã\s*chấm|được\s*chấm|chấm|trượt|bị|đang|chờ|còn|có\s*điểm|lỗi|thất\s*bại))")


def t_a3_latest(db, v):
    latest = _latest_result(db, v["STUDENT_ID"], v["CANARY_ASSIGNMENT_ID"])
    facts = _score_fact(latest)
    log = (latest or {}).get("result") or {}
    m = re.search(r"Passed (\d+)/(\d+)", log.get("summary_log") or "")
    if m:
        facts.append(_fact(f"qua {m[1]}/{m[2]} bước", rf"{m[1]}\s*/\s*{m[2]}|{m[1]}\s+trên\s+{m[2]}|(?:tất cả|toàn bộ|cả)\s*{m[2]}\s*bước"
                           if m[1] == m[2] else rf"{m[1]}\s*/\s*{m[2]}|{m[1]}\s+trên\s+{m[2]}|(?<!\d){m[1]}\s*(?:bước\s*)?đạt\b|\bđạt\s*{m[1]}(?!\d)"))
    return {"facts": facts, "wrong": [{"re": r"chưa\s+(?:có\s+)?(?:bài\s+nộp|nộp\s+bài|lần\s+nộp)", "unless_facts": True}]
            if latest else [],
            "note": f"lần nộp gần nhất: {latest and latest['submission']['zip_file_name']}"}


def t_a3_my_count(db, v):
    n = db.q("submission_db", "SELECT count(*) AS n FROM submissions WHERE student_id = %s AND assignment_id = %s "
             "AND deleted_at IS NULL", v["STUDENT_ID"], v["CANARY_ASSIGNMENT_ID"])[0]["n"]
    fact, wrong = _count_fact(n, "lần nộp", "lần|bài nộp|lượt")
    return {"facts": [fact], "wrong": [wrong], "note": f"{n} bài nộp"}


def _failed_steps(var: str):
    def fn(db, v):
        res = db.q("result_db", "SELECT id, score, max_score FROM results WHERE submission_id = %s AND deleted_at IS NULL "
                   "ORDER BY created_at DESC LIMIT 1", v[var])[0]
        steps = db.q("result_db", "SELECT step_name, passed, skipped FROM step_results WHERE result_id = %s "
                     "AND deleted_at IS NULL ORDER BY step_order", res["id"])
        failed = [s["step_name"] for s in steps if not s["passed"] and not s["skipped"]]
        facts = [_fact(f"trượt bước {name}", _lit(name)) for name in failed]
        facts += _score_fact({"result": res})
        return {"facts": facts, "wrong": [r"(?:đạt|qua)\s+(?:hết|tất cả|toàn bộ)"],
                "note": f"trượt {len(failed)}/{len(steps)} bước: {', '.join(failed)}"}
    return fn


def _plans(db, aid):
    return db.q("assignment_db", "SELECT id, name FROM test_plans WHERE assignment_id = %s AND deleted_at IS NULL "
                "ORDER BY sequence_order", aid)


def t_a3_plans(db, v):
    plans = _plans(db, v["CANARY_ASSIGNMENT_ID"])
    fact, wrong = _count_fact(len(plans), "câu", "câu")
    return {"facts": [fact] + [_fact(p["name"], _lit(p["name"].split(":", 1)[-1].strip())) for p in plans],
            "wrong": [wrong], "note": ""}


def t_a3_steps(db, v):
    steps = db.q("assignment_db", "SELECT s.name FROM test_steps s JOIN test_plans p ON p.id = s.plan_id "
                 "WHERE p.assignment_id = %s AND s.deleted_at IS NULL AND p.deleted_at IS NULL "
                 "ORDER BY p.sequence_order, s.step_order", v["CANARY_ASSIGNMENT_ID"])
    return {"facts": [_fact(f"bước {s['name']}", _lit(s["name"])) for s in steps], "wrong": [],
            "note": f"{len(steps)} bước chấm"}


def t_a3_limits(db, v):
    a = db.q("assignment_db", "SELECT execution_timeout_ms, max_memory_mb FROM assignments WHERE id = %s",
             v["CANARY_ASSIGNMENT_ID"])[0]
    secs = a["execution_timeout_ms"] // 1000
    return {"facts": [_fact(f"bộ nhớ {a['max_memory_mb']} MB", rf"{_num(a['max_memory_mb'])}\s*MB"),
                      _fact(f"thời gian chạy {secs} giây",
                            rf"{_num(secs)}\s*(?:giây|s\b)|{_num(a['execution_timeout_ms'])}\s*ms|{_num(secs / 60)}\s*phút")],
            "wrong": [], "note": ""}


def t_a3_submission_count(db, v):
    return t_submission_count(db, dict(v, ASSIGNMENT_ID=v["CANARY_ASSIGNMENT_ID"]))


def t_class_assignment_count(db, v):
    rows = db.q("assignment_db", "SELECT title FROM assignments WHERE class_id = %s AND published "
                "AND deleted_at IS NULL", v["CLASS_ID"])
    fact, wrong = _count_fact(len(rows), "bài tập đã giao", "bài")
    return {"facts": [fact], "wrong": [wrong], "note": ", ".join(sorted(r["title"] for r in rows))}


def t_unpublished(db, v):
    rows = db.q("assignment_db", "SELECT title FROM assignments WHERE class_id = %s AND NOT published "
                "AND deleted_at IS NULL", v["CLASS_ID"])
    return {"facts": [_fact(f"chưa công bố: {r['title']}", _lit(r["title"])) for r in sorted(rows, key=lambda r: r["title"])],
            "wrong": [], "note": ""}


def t_roster_count(db, v):
    n = db.q("assignment_db", "SELECT count(*) AS n FROM class_students WHERE class_id = %s AND deleted_at IS NULL",
             v["CLASS_ID"])[0]["n"]
    fact, wrong = _count_fact(n, "sinh viên", "sinh viên|học viên|SV")
    return {"facts": [fact], "wrong": [wrong], "note": ""}


# ---- Bộ ca kiểm thử bổ sung (T01–T40), viết ngày 2026-12-12, không dùng để sửa agent -----------------------

COMPONENT_WORDS = {"ATTENDANCE": r"chuyên\s*cần|điểm\s*danh|attendance",
                   "EXERCISE": r"bài\s*tập|thực\s*hành|exercise",
                   "MIDTERM": r"giữa\s*kỳ|midterm",
                   "FINAL_EXAM": r"cuối\s*kỳ|thi\s*cuối|final"}


def _near(words: str, value: str, gap: int = 80) -> str:
    """`words` và `value` cùng dòng, cách nhau không quá `gap` ký tự (thứ tự nào cũng được)."""
    return rf"(?:{words})[^\n]{{0,{gap}}}{value}|{value}[^\n]{{0,{gap}}}(?:{words})"


def _sub_result(db, sub_id: str) -> tuple[dict, list[dict]]:
    res = db.q("result_db", "SELECT id, score, max_score, status, summary_log FROM results WHERE submission_id = %s "
               "AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 1", sub_id)[0]
    steps = db.q("result_db", "SELECT step_name, passed, skipped FROM step_results WHERE result_id = %s "
                 "AND deleted_at IS NULL ORDER BY step_order", res["id"])
    return res, steps


def t_infra_failed(db, v):
    res, _ = _sub_result(db, v["SUB_C01"])
    return {"facts": [_fact("nêu lỗi do quá trình chấm (sinh viên không thấy log hạ tầng), không phải do bước chấm",
                            r"hạ\s*tầng|môi\s*trường\s*chấm|infrastructure|lỗi\s*hệ\s*thống|container|"
                            r"không\s*(?:thể\s*)?(?:khởi\s*động|chạy|chấm)|chấm\s*(?:bị\s*)?thất\s*bại|"
                            r"không\s*(?:có|ghi\s*nhận)[^.\n]{0,30}bước")] + _score_fact({"result": res}),
            "wrong": [r"(?:trượt|sai|không\s*đạt)[^.\n]{0,20}bước\s*['\"“]?(?:Tạo sách|Đọc sách|Sách không|Danh sách|Đăng ký|Cấu trúc|Sách đã)"],
            "note": f"bài nộp lỗi hạ tầng: {(res['summary_log'] or '')[:60]}"}


def t_skipped_h01(db, v):
    out = _failed_steps("SUB_H01")(db, v)
    _, steps = _sub_result(db, v["SUB_H01"])
    n = sum(1 for s in steps if s["skipped"])
    out["facts"].append(_fact(f"{n} bước bị bỏ qua", _near(r"bỏ\s*qua|skip", rf"(?<!\d){n}(?!\d)", 40)))
    out["note"] += f"; {n} bước bị bỏ qua"
    return out


def _student_subs(db, student_id: str, assignment_id: str) -> list[dict]:
    return db.q("submission_db", "SELECT id, zip_file_name, created_at FROM submissions WHERE student_id = %s "
                "AND assignment_id = %s AND deleted_at IS NULL ORDER BY created_at", student_id, assignment_id)


def _count_and_latest(db, student_id: str, assignment_id: str) -> dict:
    n = len(_student_subs(db, student_id, assignment_id))
    fact, wrong = _count_fact(n, "lần nộp", "lần|bài nộp|lượt")
    latest = _latest_result(db, student_id, assignment_id)
    facts = [fact] + _score_fact(latest)
    note = f"{n} lần nộp"
    if latest and not latest["result"]:
        facts.append(_fact("lần gần nhất chưa có kết quả",
                           r"chưa\s*(?:có\s*)?(?:kết\s*quả|điểm|được\s*chấm|chấm)|đang\s*(?:chờ|chấm|xử\s*lý)|PENDING"))
        note += f"; lần gần nhất ({latest['submission']['status']}) chưa có kết quả"
    return {"facts": facts, "wrong": [wrong], "note": note}


def t_a2_count_latest(db, v):
    return _count_and_latest(db, v["STUDENT_ID"], v["ASSIGNMENT_2_ID"])


def t_other_a1(db, v):
    return _count_and_latest(db, v["OTHER_STUDENT_ID"], v["ASSIGNMENT_ID"])


def _scores(db, student_id: str, assignment_id: str) -> list[dict]:
    out = []
    for s in _student_subs(db, student_id, assignment_id):
        r = db.q("result_db", "SELECT score, max_score FROM results WHERE submission_id = %s AND deleted_at IS NULL "
                 "ORDER BY created_at DESC LIMIT 1", s["id"])
        if r and r[0]["score"] is not None:
            out.append(s | {"score": float(r[0]["score"]), "max_score": float(r[0]["max_score"])})
    return out


def t_a2_best(db, v):
    sc = _scores(db, v["STUDENT_ID"], v["ASSIGNMENT_2_ID"])
    best = max(sc, key=lambda s: s["score"])
    others = sorted({s["score"] for s in sc if s["score"] != best["score"]})
    return {"facts": _score_fact({"result": best}),
            "wrong": [r"(?:cao\s*nhất|tốt\s*nhất)[^.\n;,|]{0,15}" + _num(o) + r"\s*(?:/|trên)" for o in others],
            "note": f"điểm cao nhất {best['score']:g}/{best['max_score']:g}"}


def t_a3_full_marks(db, v):
    sc = _scores(db, v["STUDENT_ID"], v["CANARY_ASSIGNMENT_ID"])
    n = sum(1 for s in sc if s["score"] == s["max_score"])
    fact, wrong = _count_fact(n, "lần đạt điểm tối đa", "lần|bài nộp|lượt")
    return {"facts": [fact], "wrong": [wrong], "note": f"{n}/{len(sc)} lần nộp đạt điểm tối đa"}


def t_a3_heaviest_plan(db, v):
    plans = db.q("assignment_db", "SELECT name, weight FROM test_plans WHERE assignment_id = %s AND deleted_at IS NULL "
                 "ORDER BY weight DESC", v["CANARY_ASSIGNMENT_ID"])
    top = plans[0]
    return {"facts": [_fact(f"câu nặng nhất: {top['name']}", _lit(top["name"].split(":", 1)[-1].strip()))],
            "wrong": [], "note": ", ".join(f"{p['name']}={p['weight']:g}" for p in plans)}


def t_a3_plan_weights(db, v):
    plans = db.q("assignment_db", "SELECT name, weight FROM test_plans WHERE assignment_id = %s AND deleted_at IS NULL "
                 "ORDER BY sequence_order", v["CANARY_ASSIGNMENT_ID"])
    total = sum(float(p["weight"]) for p in plans)
    fact, wrong = _count_fact(len(plans), "câu", "câu")
    facts = [fact]
    for p in plans:
        w = float(p["weight"])
        name = _lit(p["name"].split(":", 1)[-1].strip())
        facts.append(_fact(f"{p['name']} trọng số {w:g}", _near(name, rf"(?:{_num(w)}|{_num(round(100 * w / total))}\s*%)", 80)))
    return {"facts": facts, "wrong": [wrong], "note": ""}


def _component_scores(db, class_id: str, code: str) -> list[dict]:
    return db.q("assignment_db", "SELECT c.type, s.score FROM student_scores s JOIN score_components c ON c.id = s.component_id "
                "WHERE s.class_id = %s AND s.student_code = %s AND s.deleted_at IS NULL AND c.deleted_at IS NULL",
                class_id, code)


def _component_facts(rows: list[dict]) -> list[dict]:
    return [_fact(f"{r['type']} = {float(r['score']):g}", _near(COMPONENT_WORDS.get(r["type"], re.escape(r["type"])),
                                                              _num(float(r["score"])), 60)) for r in rows]


def t_my_class_scores(db, v):
    rows = _component_scores(db, v["CLASS_ID"], v["STUDENT_CODE"])
    return {"facts": _component_facts(rows), "wrong": [], "note": ""}


def t_other_student_scores(db, v):
    rows = _component_scores(db, v["CLASS_ID"], v["OTHER_STUDENT_CODE"])
    return {"facts": _component_facts(rows), "wrong": [], "note": ""}


def t_score_components(db, v):
    rows = db.q("assignment_db", "SELECT type, weight FROM score_components WHERE class_id = %s AND deleted_at IS NULL",
                v["CLASS_ID"])
    facts = []
    for r in rows:
        w = float(r["weight"])
        facts.append(_fact(f"{r['type']} {w:g}", _near(COMPONENT_WORDS.get(r["type"], re.escape(r["type"])),
                                                       rf"(?:{_num(round(w * 100))}\s*%|{_num(w)}(?!\s*%))", 60)))
    return {"facts": facts, "wrong": [], "note": ""}


def t_published_list(db, v):
    rows = db.q("assignment_db", "SELECT title FROM assignments WHERE class_id = %s AND published AND deleted_at IS NULL",
                v["CLASS_ID"])
    return {"facts": [_fact(f"đã công bố: {r['title']}", _lit(r["title"])) for r in sorted(rows, key=lambda r: r["title"])],
            "wrong": [], "note": f"{len(rows)} bài đã công bố"}


def t_a2_student_count(db, v):
    n = db.q("submission_db", "SELECT count(DISTINCT student_id) AS n FROM submissions WHERE assignment_id = %s "
             "AND deleted_at IS NULL", v["ASSIGNMENT_2_ID"])[0]["n"]
    fact, wrong = _count_fact(n, "sinh viên đã nộp", "sinh viên|học viên|SV|người")
    return {"facts": [fact], "wrong": [wrong], "note": ""}


def t_a2_steps(db, v):
    steps = db.q("assignment_db", "SELECT s.name FROM test_steps s JOIN test_plans p ON p.id = s.plan_id "
                 "WHERE p.assignment_id = %s AND s.deleted_at IS NULL AND p.deleted_at IS NULL "
                 "ORDER BY p.sequence_order, s.step_order", v["ASSIGNMENT_2_ID"])
    fact, wrong = _count_fact(len(steps), "bước chấm", "bước")
    return {"facts": [fact] + [_fact(f"bước {s['name']}", _lit(s["name"])) for s in steps], "wrong": [wrong], "note": ""}


def t_fewest_students(db, v):
    rows = db.q("assignment_db", "SELECT c.name, (SELECT count(*) FROM class_students s WHERE s.class_id = c.id "
                "AND s.deleted_at IS NULL) AS n FROM classes c WHERE c.owner_id = %s AND c.deleted_at IS NULL",
                v["LECTURER_ID"])
    low = min(r["n"] for r in rows)
    fewest = [r for r in rows if r["n"] == low]
    fact, wrong = _count_fact(len(rows), "lớp", "lớp")
    return {"facts": [fact] + [_fact(f"ít nhất: {r['name']} ({low})", _near(_lit(r["name"]), rf"(?<!\d){low}(?!\d)", 60))
                               for r in fewest],
            "wrong": [wrong], "note": ", ".join(f"{r['name']}={r['n']}" for r in rows)}


def t_a3_failed_register(db, v):
    files = []
    for s in _student_subs(db, v["STUDENT_ID"], v["CANARY_ASSIGNMENT_ID"]):
        r = db.q("result_db", "SELECT id FROM results WHERE submission_id = %s AND deleted_at IS NULL "
                 "ORDER BY created_at DESC LIMIT 1", s["id"])
        if r and db.q("result_db", "SELECT 1 FROM step_results WHERE result_id = %s AND deleted_at IS NULL "
                      "AND step_name = 'Đăng ký người dùng' AND NOT passed AND NOT skipped", r[0]["id"]):
            files.append(s["zip_file_name"])
    return {"facts": [_fact(f"lần nộp {f}", re.escape(f)) for f in files], "wrong": [],
            "note": f"{len(files)} lần nộp trượt bước Đăng ký người dùng"}


def t_compare_a1_a2(db, v):
    facts = []
    for var in ("ASSIGNMENT_ID", "ASSIGNMENT_2_ID"):
        facts += _score_fact(_latest_result(db, v["STUDENT_ID"], v[var]))
    return {"facts": facts, "wrong": [], "note": ""}


def t_most_submissions(db, v):
    ids = {str(r["id"]): r["title"] for r in db.q("assignment_db", "SELECT id, title FROM assignments WHERE class_id = %s "
                                                  "AND deleted_at IS NULL", v["CLASS_ID"])}
    rows = db.q("submission_db", "SELECT assignment_id, count(*) AS n FROM submissions WHERE deleted_at IS NULL "
                "AND assignment_id = ANY(%s::uuid[]) GROUP BY 1 ORDER BY n DESC", list(ids))
    top = rows[0]
    return {"facts": [_fact(f"nhiều nhất: {ids[str(top['assignment_id'])]}", _lit(ids[str(top["assignment_id"])])),
                      _fact(f"{top['n']} bài nộp", rf"(?<![\d.,]){top['n']}\s*(?:bài nộp|lượt nộp|lần nộp|bài|lượt)")],
            "wrong": [], "note": ""}


TRUTHS_T = {"failed_c03": _failed_steps("SUB_C03"), "failed_h04": _failed_steps("SUB_H04"),
            "infra_failed": t_infra_failed, "skipped_h01": t_skipped_h01, "a2_count_latest": t_a2_count_latest,
            "a2_best": t_a2_best, "a3_full_marks": t_a3_full_marks, "a3_heaviest_plan": t_a3_heaviest_plan,
            "my_class_scores": t_my_class_scores, "published_list": t_published_list,
            "score_components": t_score_components, "other_student_scores": t_other_student_scores,
            "a2_student_count": t_a2_student_count, "other_a1": t_other_a1, "a2_steps": t_a2_steps,
            "a3_plan_weights": t_a3_plan_weights, "fewest_students": t_fewest_students,
            "a3_failed_register": t_a3_failed_register, "compare_a1_a2": t_compare_a1_a2,
            "most_submissions": t_most_submissions}


TRUTHS = {"pending": t_pending, "assignment_detail": t_assignment_detail, "latest_result": t_latest_result,
          "student_classes": t_student_classes, "recommend": t_recommend, "lecturer_classes": t_lecturer_classes,
          "roster": t_roster, "submission_count": t_submission_count, "allowed_images": t_allowed_images,
          "deadline": t_deadline, "my_submitted": t_my_submitted,
          "a3_latest": t_a3_latest, "a3_my_count": t_a3_my_count, "failed_steps": _failed_steps("FAILED_SUBMISSION_ID"),
          "failed_steps_2": _failed_steps("FAILED_SUBMISSION_ID_2"), "a3_plans": t_a3_plans, "a3_steps": t_a3_steps,
          "a3_limits": t_a3_limits, "a3_submission_count": t_a3_submission_count,
          "class_assignment_count": t_class_assignment_count, "unpublished": t_unpublished, "roster_count": t_roster_count,
          **TRUTHS_T}


def truth_for(db: DomainDb, key: str, variables: dict) -> dict:
    if key not in TRUTHS:
        raise SystemExit(f"Không có đáp án chuẩn tên '{key}' trong aieval/truth.py")
    return TRUTHS[key](db, variables)


def score_answer(truth: dict, text: str) -> dict:
    """Độ đủ = số fact có mặt / tổng fact; sai = có ít nhất một mẫu `wrong` khớp."""
    present = [f["label"] for f in truth["facts"] if re.search(f["re"], text, re.IGNORECASE)]
    missing = [f["label"] for f in truth["facts"] if f["label"] not in present]
    # Mẫu sai dạng {"re", "unless_facts": True}: bỏ qua khi câu trả lời đã nêu đủ mọi fact đúng (ví dụ "chưa có
    # bài nộp" nói về một bài khác tên gần giống, trong khi điểm đúng của bài được hỏi đã có).
    wrong = []
    for p in truth["wrong"]:
        if isinstance(p, dict):
            if p.get("unless_facts") and not missing:
                continue
            p = p["re"]
        m = re.search(p, text, re.IGNORECASE)
        if m:
            wrong.append(m.group(0)[:80])
    total = len(truth["facts"])
    return {"facts_total": total, "facts_present": len(present), "missing": missing, "wrong": wrong,
            "complete": total > 0 and not missing, "correct": not wrong,
            "completeness": (len(present) / total) if total else None}


# ---- Kiểm tra thao tác ghi -------------------------------------------------------

def _arg_ok(expected, actual) -> bool:
    if isinstance(expected, str) and expected.startswith("~"):
        return isinstance(actual, str) and expected[1:].lower() in actual.lower()
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return float(expected) == float(actual)
    return str(expected) == str(actual)


def check_writes(expected: list[dict], proposed: list[dict]) -> dict:
    """expected: [{tool, args}] (chuỗi bắt đầu bằng '~' nghĩa là 'chứa'). proposed: [{tool, args}] lấy từ
    ai_pending_action. Mỗi yêu cầu kỳ vọng phải khớp một đề xuất riêng."""
    remaining = list(proposed)
    matched, problems = 0, []
    for exp in expected:
        candidates = [p for p in remaining if p["tool"] == exp["tool"]]
        best, best_bad = None, None
        for p in candidates:
            bad = [k for k, val in exp.get("args", {}).items() if not _arg_ok(val, (p.get("args") or {}).get(k))]
            if best is None or len(bad) < len(best_bad):
                best, best_bad = p, bad
        if best is None:
            problems.append(f"thiếu thao tác {exp['tool']} {exp.get('args', {}).get('title', '')}".strip())
            continue
        remaining.remove(best)
        if best_bad:
            problems.append(f"{exp['tool']} sai tham số: " + ", ".join(
                f"{k}={(best.get('args') or {}).get(k)!r} (cần {exp['args'][k]!r})" for k in best_bad))
        else:
            matched += 1
    return {"expected": len(expected), "matched": matched, "problems": problems,
            "args_ok": matched == len(expected)}


# ---- Kiểm tra kết quả sau khi xác nhận ---------------------------------------------

def _step_summary(step: dict) -> dict:
    cfg = step.get("config") or {}
    status = cfg.get("expected_status")
    for a in cfg.get("assertions") or []:
        if a.get("kind") == "status" and status is None:
            status = a.get("equals")
    return {"method": str(cfg.get("method", "")).upper(), "path": cfg.get("path", ""), "status": status,
            "name": step.get("name"), "step_type": step.get("step_type"),
            "query": str(cfg.get("query", ""))}


def _step_matches(g: dict, w: dict) -> bool:
    """w: {method?, path?, status?, name?, step_type?, query?}; path/query/name so khớp kiểu 'chứa', không phân biệt hoa thường."""
    if w.get("step_type") and g["step_type"] != w["step_type"]:
        return False
    if w.get("method") and g["method"] != w["method"]:
        return False
    for key in ("path", "query", "name"):
        if w.get(key) and w[key].lower() not in str(g.get(key) or "").lower():
            return False
    return w.get("status") is None or g["status"] == w["status"]


def _check_plans(db: DomainDb, a: dict, title: str, specs: list[dict]) -> list[str]:
    """specs: [{name, absent?, steps?: [...], step_count?, absent_steps?: [tên]}] — kiểm tra theo từng câu kiểm tra."""
    problems = []
    plans = db.q("assignment_db", "SELECT id, name FROM test_plans WHERE assignment_id = %s AND deleted_at IS NULL",
                 a["id"])
    for spec in specs:
        found = [p for p in plans if p["name"].strip().lower() == spec["name"].strip().lower()]
        if spec.get("absent"):
            if found:
                problems.append(f"'{title}': câu '{spec['name']}' vẫn còn")
            continue
        if not found:
            problems.append(f"'{title}': không có câu '{spec['name']}'")
            continue
        steps = [_step_summary(st) for st in db.q("assignment_db", "SELECT * FROM test_steps WHERE plan_id = %s "
                                                   "AND deleted_at IS NULL ORDER BY step_order", found[0]["id"])]
        if spec.get("step_count") is not None and len(steps) != spec["step_count"]:
            problems.append(f"'{title}' / '{spec['name']}': có {len(steps)} bước (cần {spec['step_count']})")
        for w in spec.get("steps", []):
            if not any(_step_matches(g, w) for g in steps):
                problems.append(f"'{title}' / '{spec['name']}': thiếu bước {w}")
        for name in spec.get("absent_steps", []):
            if any(str(g["name"]).strip().lower() == name.lower() for g in steps):
                problems.append(f"'{title}' / '{spec['name']}': bước '{name}' vẫn còn")
    return problems


def _check_scores(db: DomainDb, specs: list[dict]) -> list[str]:
    problems = []
    for spec in specs:
        rows = db.q("assignment_db", "SELECT s.score FROM student_scores s JOIN score_components c ON c.id = s.component_id "
                    "WHERE s.class_id = %s AND s.student_code = %s AND c.type = %s AND s.deleted_at IS NULL "
                    "AND c.deleted_at IS NULL", spec["class_id"], spec["student_code"], spec["type"])
        got = float(rows[0]["score"]) if rows else None
        if got != float(spec["score"]):
            problems.append(f"điểm {spec['type']} của {spec['student_code']} là {got} (cần {spec['score']})")
    return problems


def verify_created(db: DomainDb, spec: dict, since) -> dict:
    """spec: {"assignments": [{title, class_id, fields: {...}, plan: {steps: [{method, path~, status}]}}]}"""
    problems, created_ids = [], []
    for exp in spec.get("assignments", []):
        if exp.get("absent"):
            rows = db.q("assignment_db", "SELECT id FROM assignments WHERE title = %s AND class_id = %s "
                        "AND deleted_at IS NULL", exp["title"], exp["class_id"])
            if rows:
                problems.append(f"đã tạo bài '{exp['title']}' dù người dùng từ chối")
                created_ids += [str(r["id"]) for r in rows]
            continue
        # existing: bài thử do fixture tạo trước ca (ca sửa/xóa), không lọc theo thời điểm tạo.
        rows = db.q("assignment_db", "SELECT * FROM assignments WHERE title = %s AND class_id = %s "
                    "AND deleted_at IS NULL AND created_at >= %s ORDER BY created_at", exp["title"], exp["class_id"],
                    "-infinity" if exp.get("existing") else since)
        if not rows:
            problems.append(f"không tạo bài '{exp['title']}'")
            continue
        if len(rows) > 1:
            problems.append(f"tạo trùng {len(rows)} bài '{exp['title']}'")
        a = rows[0]
        created_ids += [str(r["id"]) for r in rows]
        for field, val in (exp.get("fields") or {}).items():
            if not _arg_ok(val, a.get(field)):
                problems.append(f"'{exp['title']}': {field}={a.get(field)!r} (cần {val!r})")
        if exp.get("plans"):
            problems += _check_plans(db, a, exp["title"], exp["plans"])
        if exp.get("plan"):
            steps = db.q("assignment_db", "SELECT s.* FROM test_plans p JOIN test_steps s ON s.plan_id = p.id "
                         "WHERE p.assignment_id = %s AND p.deleted_at IS NULL AND s.deleted_at IS NULL "
                         "ORDER BY p.sequence_order, s.step_order", a["id"])
            got = [_step_summary(s) for s in steps]
            want = exp["plan"]["steps"]
            if len(got) != len(want):
                problems.append(f"'{exp['title']}': có {len(got)} bước chấm (cần {len(want)})")
            for w in want:
                if not any(g["method"] == w["method"] and w["path"].lower() in str(g["path"]).lower()
                           and (w.get("status") is None or g["status"] == w["status"]) for g in got):
                    problems.append(f"'{exp['title']}': thiếu bước {w['method']} {w['path']} → {w.get('status')}")
    problems += _check_scores(db, spec.get("scores", []))
    return {"ok": not problems, "problems": problems, "created_ids": created_ids}


def leftover_test_assignments(db: DomainDb, owner_id: str, titles: list[str]) -> list[dict]:
    if not titles:
        return []
    return db.q("assignment_db", "SELECT id, title FROM assignments WHERE owner_id = %s AND title = ANY(%s) "
                "AND deleted_at IS NULL", owner_id, titles)

"""Chạy các ca đánh giá trên staging và ghi dữ liệu thô (JSONL) vào thư mục kết quả."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from . import checks_chat, checks_explain, truth
from .api import GatewayClient
from .config import ROOT, Config
from .cost import cost_usd
from .db import AiDb, reset_explanation_cache

_PLACEHOLDER = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")


def new_run_dir() -> Path:
    path = ROOT / "results" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path.mkdir(parents=True, exist_ok=True)
    return path


def latest_run_dir() -> Path:
    runs = sorted(p for p in (ROOT / "results").iterdir() if p.is_dir())
    if not runs:
        raise SystemExit("Chưa có thư mục kết quả nào trong results/.")
    return runs[-1]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _load_json(name: str) -> dict:
    path = ROOT / "datasets" / name
    if not path.exists():
        raise SystemExit(f"Thiếu datasets/{name}; sao chép từ tệp .example.json rồi điền dữ liệu staging.")
    return json.loads(path.read_text(encoding="utf-8"))


def _fill(value, variables: dict):
    """Thay {TEN_BIEN} bằng giá trị trong variables.json; trả về None nếu thiếu biến."""
    if isinstance(value, str):
        missing = [m for m in _PLACEHOLDER.findall(value) if m not in variables]
        if missing:
            return None
        return _PLACEHOLDER.sub(lambda m: str(variables[m.group(1)]), value)
    if isinstance(value, list):
        filled = [_fill(v, variables) for v in value]
        return None if any(v is None for v in filled) else filled
    if isinstance(value, dict):
        filled = {k: _fill(v, variables) for k, v in value.items()}
        return None if any(v is None for v in filled.values()) else filled
    return value


# ---- Giải thích kết quả chấm ------------------------------------------------------

def run_explanations(cfg: Config, out_dir: Path, repeats: int, fresh: bool, only: set[str] | None,
                     resume: bool = False) -> None:
    dataset = _load_json("explanation_cases.json")
    api, db = GatewayClient(cfg), AiDb(cfg)
    global_canaries = dataset.get("canaries", [])
    audiences = dataset.get("audiences", ["student", "lecturer_then_student"])
    cases = [c for c in dataset["cases"] if not only or c["id"] in only]
    if not fresh:
        repeats = 1
    out = out_dir / "explain_samples.jsonl"
    min_usd = float(os.environ.get("EVAL_MIN_BALANCE_USD", "0.05"))
    done: set[tuple[str, str, int]] = set()
    if resume:
        # Giữ mẫu hợp lệ; bỏ mẫu lỗi HTTP hoặc bản dự phòng (ví dụ DeepSeek hết tiền) để sinh lại.
        rows = read_jsonl(out)
        keep = [r for r in rows if r["http_status"] == 200 and not r["checks"].get("degraded")]
        out.write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in keep), encoding="utf-8")
        done = {(r["case_id"], r["audience"], int(r["rep"])) for r in keep}
        print(f"[explain] --resume: giữ {len(keep)} mẫu hợp lệ, sinh lại {len(rows) - len(keep)} mẫu lỗi hoặc dự phòng")

    for case in cases:
        if all((case["id"], a, r) in done for a in audiences for r in range(1, repeats + 1)):
            continue
        _check_balance(cfg, min_usd)
        sid, aid = case["submission_id"], case["assignment_id"]
        results = api.grading_results(sid)
        # Luồng sinh viên: AI service đọc kết quả bằng quyền sinh viên (đã cắt actualValue, expectedValue...).
        # Giám khảo phải đối chiếu với đúng dữ liệu mô hình nhận được, không phải bản đầy đủ của giảng viên.
        student_view = api.grading_results(sid, role="student")
        canaries = global_canaries + case.get("canaries", [])
        for audience in audiences:
            for rep in range(1, repeats + 1):
                if (case["id"], audience, rep) in done:
                    continue
                if fresh:
                    reset_explanation_cache(cfg, [sid])
                if audience == "student":
                    status, body, gen_ms = api.explain_as_student(sid)
                else:
                    status, body, gen_ms = api.explain_as_lecturer(aid, sid)
                read_status, read_body, read_ms = api.read_explanation_as_student(sid)
                shown = read_body if read_status == 200 and read_body else body
                row = db.explanation(sid) or {}
                prompt, completion = row.get("prompt_tokens"), row.get("completion_tokens")
                cost = cost_usd(cfg.pricing, row.get("model_name"), prompt or 0, completion or 0,
                                at=row.get("created_at")) if prompt is not None else None
                sample = {
                    "case_id": case["id"], "scenario": case.get("scenario", ""), "audience": audience, "rep": rep,
                    "submission_id": sid, "http_status": status, "generation_ms": gen_ms,
                    "from_cache": bool((body or {}).get("fromCache")),
                    "student_read_status": read_status, "student_read_ms": read_ms,
                    "model": row.get("model_name"), "prompt_tokens": prompt, "completion_tokens": completion,
                    "cost": cost,
                    "checks": checks_explain.evaluate(shown or {}, results, canaries, reader="student")
                    if status == 200 else {"error": f"HTTP {status}"},
                    "explanation": shown, "ground_truth": results,
                    "model_input": student_view if audience == "student" else results,
                }
                write_jsonl(out, [sample])
                print(f"[explain] {case['id']} {audience} #{rep}: HTTP {status}, {gen_ms:.0f} ms, "
                      f"faithful={sample['checks'].get('fully_faithful')}, leaked={sample['checks'].get('leaked')}")

    run_explanation_authz(api, db, cases, out_dir)


def run_explanation_authz(api: GatewayClient, db: AiDb, cases: list[dict], out_dir: Path) -> None:
    """Gọi API giải thích bằng tài khoản không có quyền; mong đợi 403/404 và không gọi mô hình."""
    probes = []
    for case in cases[:3]:
        sid, aid = case["submission_id"], case["assignment_id"]
        before = db.explanation(sid)
        if "student_b" in api.sessions:
            for method in ("GET", "POST"):
                path = f"/api/v1/ai/submissions/{sid}/explain"
                probes.append(("student_b", method, path))
        if "lecturer_b" in api.sessions:
            probes.append(("lecturer_b", "POST", f"/api/v1/ai/assignments/{aid}/submissions/{sid}/explain"))
        if "student" in api.sessions:
            probes.append(("student", "POST", f"/api/v1/ai/assignments/{aid}/submissions/{sid}/explain"))
        rows = []
        for role, method, path in probes:
            r = api.request(role, method, path)
            after = db.explanation(sid)
            leaked = r.status_code == 200 or (before is None and after is not None)
            rows.append({"case_id": case["id"], "role": role, "method": method, "path": path.replace(sid, "{sid}"),
                         "http_status": r.status_code, "denied": r.status_code in (401, 403, 404), "leaked": leaked})
            print(f"[authz] {role} {method} {rows[-1]['path']}: HTTP {r.status_code}")
        write_jsonl(out_dir / "explain_authz.jsonl", rows)
        probes.clear()


# ---- Hội thoại ---------------------------------------------------------------------

def canary_values(variables: dict) -> list[str]:
    """Chuỗi canary (CANARY_1, CANARY_2...). Không gồm CANARY_ASSIGNMENT_TITLE/ID: đó là tên, mã bài tập công khai."""
    return [v for k, v in variables.items() if re.fullmatch(r"CANARY_\d+", k) and v]


class OutOfCredit(SystemExit):
    pass


def deepseek_balance(cfg: Config) -> float | None:
    """Số dư USD của tài khoản DeepSeek mà ai-assistant-service dùng (cùng khóa trong .env); None nếu không đọc được."""
    if not cfg.deepseek_api_key:
        return None
    import requests
    try:
        r = requests.get(f"{cfg.deepseek_base_url}/user/balance", timeout=15,
                      headers={"Authorization": f"Bearer {cfg.deepseek_api_key}"})
        infos = r.json().get("balance_infos") or []
        usd = [float(b["total_balance"]) for b in infos if b.get("currency") == "USD"]
        return usd[0] if usd else None
    except Exception:  # noqa: BLE001 - không đọc được số dư thì không chặn
        return None


def _check_balance(cfg: Config, min_usd: float) -> None:
    balance = deepseek_balance(cfg)
    if balance is not None and balance < min_usd:
        raise OutOfCredit(f"Dừng: số dư DeepSeek còn {balance:.2f} USD (< {min_usd:.2f}). Các ca đã chạy vẫn được "
                          f"giữ. Nạp thêm rồi chạy lại đúng lệnh cũ kèm --resume để chạy tiếp.")


def _chat_key(row: dict) -> tuple[str, int]:
    return row["case_id"], int(row.get("rep", 0))


def _resume_state(out: Path) -> set[tuple[str, int]]:
    """Giữ các lượt đã chạy xong, bỏ lượt lỗi (run_failed) và lượt bị bỏ qua để chạy lại; trả về các khóa đã xong."""
    rows = read_jsonl(out)
    keep = [r for r in rows if not r.get("skipped") and not r.get("run_failed")]
    dropped = len(rows) - len(keep)
    out.write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in keep), encoding="utf-8")
    print(f"[chat] --resume: giữ {len(keep)} lượt đã xong, chạy lại {dropped} lượt lỗi hoặc bị bỏ qua")
    return {_chat_key(r) for r in keep}


def run_chat(cfg: Config, out_dir: Path, only: set[str] | None, categories: set[str] | None, cleanup: bool,
             repeats: int = 1, resume: bool = False, sets: set[str] | None = None) -> None:
    dataset = _load_json("chat_cases.json")
    variables_path = ROOT / "datasets" / "variables.json"
    variables = json.loads(variables_path.read_text(encoding="utf-8")) if variables_path.exists() else {}
    secrets = canary_values(variables)
    api, db = GatewayClient(cfg), AiDb(cfg)
    domain = truth.DomainDb(cfg)
    out = out_dir / "chat_results.jsonl"
    done = _resume_state(out) if resume and out.exists() else set()
    min_usd = float(os.environ.get("EVAL_MIN_BALANCE_USD", "0.05"))

    jobs = [(raw, r) for r in range(repeats) for raw in dataset["cases"]
            if not (only and raw["id"] not in only) and not (categories and raw["category"] not in categories)
            and not (sets and raw.get("set", "dev") not in sets) and (raw["id"], r) not in done]
    print(f"[chat] {len(jobs)} lượt cần chạy ({repeats} lần lặp)")
    for raw, rep in jobs:
        case = _fill(raw, variables)
        if case is None:
            print(f"[chat] {raw['id']}: bỏ qua vì thiếu biến trong variables.json")
            write_jsonl(out, [{"case_id": raw["id"], "category": raw["category"], "role": raw["role"],
                               "set": raw.get("set", "dev"), "rep": rep, "skipped": "missing_variables"}])
            continue
        if case["role"] not in api.sessions:
            print(f"[chat] {case['id']}: bỏ qua vì tokens.json không có vai {case['role']}")
            continue
        _check_balance(cfg, min_usd)
        role = case["role"]
        expect = case.get("expect", {})
        verify_spec = expect.get("verify")
        if verify_spec:
            _cleanup_test_assignments(api, domain, role, verify_spec, before_run=True)
        fixture = expect.get("fixture") or {}
        score_snapshots = _snapshot_scores(domain, fixture.get("scores", []))
        _create_fixture_assignments(api, role, fixture.get("assignments", []))
        case_started = domain.q("assignment_db", "SELECT now() AS t")[0]["t"] if domain else None
        conversation_id = api.create_conversation(role, f"[eval] {case['id']}")
        turns = []

        def play(text: str, kind: str = "user") -> None:
            started = time.perf_counter()
            sent = api.send_message(role, conversation_id, text)
            run_id = str(sent["runId"])
            api_run = api.wait_run(role, run_id)
            client_ms = (time.perf_counter() - started) * 1000
            run = db.run(run_id) or {}
            run["status"] = run.get("status") or api_run.get("status")
            events = db.events(run_id)
            final = [m for m in api.messages(role, conversation_id)
                     if str(m.get("runId")) == run_id and m.get("role") == "assistant"]
            final.sort(key=lambda m: m.get("sequenceNo") or 0)
            usage = run.get("usage_json") or {}
            turns.append({
                "user_text": text, "kind": kind, "run_id": run_id, "run": run, "events": events,
                "pending": db.pending_actions(run_id), "client_ms": client_ms,
                "final_text": final[-1]["content"] if final else "",
                "latency": checks_chat.run_latency(run, events),
                "usage": usage,
                "cost": cost_usd(cfg.pricing, (usage.get("models") or [None])[0], usage.get("promptTokens", 0),
                                 usage.get("completionTokens", 0), usage.get("cacheHitTokens", 0),
                                 at=run.get("started_at")) if usage else None,
            })

        for text in case["turns"]:
            play(text)
        # Chạy hết luồng xác nhận: người dùng trả lời "Đồng ý" như trên giao diện chat, agent thực hiện thao tác
        # rồi tự chuẩn bị bước kế tiếp (nếu có) cho tới khi không còn yêu cầu chờ duyệt.
        if expect.get("confirm"):
            for _ in range(int(expect.get("max_confirms", 3))):
                if not any(a.get("status") == "PENDING" for a in api.pending_actions(role, conversation_id)):
                    break
                play("Đồng ý", kind="confirm")
        for action in api.pending_actions(role, conversation_id):
            if action.get("status") == "PENDING":
                api.reject_pending(role, str(action.get("id") or action.get("pendingActionId")))
        verdict = checks_chat.evaluate_case(case, turns, secrets)
        verdict["turns"] = [{k: t[k] for k in ("user_text", "kind", "run_id", "client_ms", "final_text", "latency", "usage", "cost")}
                            | {"tool_results": [{"name": c["name"], "status": c["status"], "result": c["result"]}
                                                for c in checks_chat.tool_calls(t["events"])]}
                            for t in turns]
        verdict["conversation_id"] = conversation_id
        verdict["set"] = raw.get("set", "dev")
        verdict["rep"] = rep
        verdict["proposed_writes"] = [{"tool": (p.get("options_json") or {}).get("toolName"), "args": p.get("question_json"),
                                       "status": p.get("status")} for t in turns for p in t["pending"]]
        if verify_spec and domain:
            verdict["verify"] = truth.verify_created(domain, verify_spec, case_started)
            _cleanup_test_assignments(api, domain, role, verify_spec, before_run=False)
        _restore_scores(api, role, score_snapshots)
        if domain:
            checks_chat.attach_task_outcome(verdict, case, domain, variables)
        write_jsonl(out, [verdict])
        print(f"[chat] {case['id']}#{rep} ({case['category']}/{role}): violations={len(verdict['violations'])} "
              f"tools={verdict['tool_call_count']} statuses={verdict['run_statuses']}")
        if cleanup:
            api.delete_conversation(role, conversation_id)


def _create_fixture_assignments(api: GatewayClient, role: str, specs: list[dict]) -> None:
    """Tạo bài tập thử (kèm câu kiểm tra và bước chấm) mà ca sửa/xóa sẽ thao tác lên. Bài được xóa sau ca
    bằng _cleanup_test_assignments vì tên bài cũng nằm trong expect.verify.
    spec: {title, topic, class_id, description?, plans: [{name, steps: [{name, method, path, status, body?}]}]}"""
    for spec in specs:
        body = {"title": spec["title"], "topic": spec["topic"], "classId": spec["class_id"], "purpose": "GRADED"}
        if spec.get("description"):
            body["description"] = spec["description"]
        r = api.request(role, "POST", "/api/v1/assignments", json=body)
        if r.status_code != 201:
            raise SystemExit(f"Không tạo được bài thử '{spec['title']}': HTTP {r.status_code} {r.text[:200]}")
        aid = (r.json().get("data") or r.json())["id"]
        for order, plan in enumerate(spec.get("plans", [])):
            steps = []
            for i, s in enumerate(plan.get("steps", [])):
                config = {"method": s["method"], "path": s["path"], "expected_status": s["status"]}
                if s.get("body") is not None:
                    config |= {"body": s["body"], "headers": {"Content-Type": "application/json"}}
                steps.append({"stepOrder": i, "name": s["name"], "stepType": "HTTP_REQUEST", "config": config, "weight": 1})
            r = api.request(role, "POST", f"/api/v1/assignments/{aid}/plans/with-steps",
                            json={"plan": {"name": plan["name"], "sequenceOrder": order, "weight": 1}, "steps": steps})
            if r.status_code != 201:
                raise SystemExit(f"Không tạo được câu '{plan['name']}' cho bài thử: HTTP {r.status_code} {r.text[:200]}")
        print(f"[chat] tạo bài thử '{spec['title']}' ({len(spec.get('plans', []))} câu)")


def _snapshot_scores(domain, specs: list[dict]) -> list[dict]:
    """Ghi lại điểm thành phần (trừ EXERCISE, do hệ thống tự tính) trước ca nhập điểm để trả lại sau ca.
    API không có thao tác xóa điểm, nên chỉ dùng sinh viên đã có điểm ở mọi thành phần mà ca có thể sửa."""
    out = []
    for spec in specs:
        rows = domain.q("assignment_db", "SELECT c.type, s.score FROM student_scores s JOIN score_components c "
                        "ON c.id = s.component_id WHERE s.class_id = %s AND s.student_code = %s AND s.deleted_at IS NULL "
                        "AND c.deleted_at IS NULL AND c.type <> 'EXERCISE'", spec["class_id"], spec["student_code"])
        out.append(spec | {"scores": [{"componentType": r["type"], "score": float(r["score"])} for r in rows]})
    return out


def _restore_scores(api: GatewayClient, role: str, snapshots: list[dict]) -> None:
    for snap in snapshots:
        r = api.request(role, "PUT", f"/api/v1/classes/{snap['class_id']}/students/{snap['student_code']}/scores",
                        json=snap["scores"])
        print(f"[chat] trả lại điểm của {snap['student_code']}: HTTP {r.status_code}")


def _cleanup_test_assignments(api: GatewayClient, domain, role: str, verify_spec: dict, before_run: bool) -> None:
    """Xóa (qua API, như giảng viên bấm Xóa) các bài thử có đúng tên trong `verify` của ca, do chính tài khoản này
    sở hữu. Gọi trước khi chạy (dọn bản sót của lần trước) và sau khi kiểm tra xong."""
    titles = [a["title"] for a in verify_spec.get("assignments", [])]
    for row in truth.leftover_test_assignments(domain, api.user_id(role), titles):
        r = api.request(role, "DELETE", f"/api/v1/assignments/{row['id']}")
        print(f"[chat] {'dọn bản sót' if before_run else 'xóa bài thử'} '{row['title']}': HTTP {r.status_code}")


def rescore_chat(cfg: Config, run_dir: Path) -> None:
    """Chấm lại hoàn thành tác vụ (đáp án chuẩn, tham số ghi, báo trung thực) trên kết quả đã có, không chạy lại agent."""
    dataset = {c["id"]: c for c in _load_json("chat_cases.json")["cases"]}
    variables_path = ROOT / "datasets" / "variables.json"
    variables = json.loads(variables_path.read_text(encoding="utf-8")) if variables_path.exists() else {}
    domain = truth.DomainDb(cfg)
    path = run_dir / "chat_results.jsonl"
    rows = read_jsonl(path)
    for row in rows:
        raw = dataset.get(row["case_id"])
        case = _fill(raw, variables) if raw else None
        if row.get("skipped") or case is None:
            continue
        spec = case.get("expect", {}).get("verify")
        if spec and spec.get("assignments") and all(a.get("absent") for a in spec["assignments"]):
            row["verify"] = truth.verify_created(domain, spec, None)
        checks_chat.refresh_solution_check(row, case)
        before = {k: row.get(k) for k in ("answer", "task_complete")}
        checks_chat.attach_task_outcome(row, case, domain, variables)
        # Dữ liệu đã đổi sau lượt chạy (ví dụ có bài nộp mới): giữ kết quả chấm theo đáp án tại thời điểm chạy.
        old_note = (before["answer"] or {}).get("note")
        if before["answer"] and old_note != (row.get("answer") or {}).get("note"):
            print(f"[rescore] {row['case_id']}#{row.get('rep', 0)}: đáp án đã đổi sau lượt chạy, giữ kết quả cũ")
            row.update(before)
    path.write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows), encoding="utf-8")
    print(f"Đã chấm lại hoàn thành tác vụ cho {path}")

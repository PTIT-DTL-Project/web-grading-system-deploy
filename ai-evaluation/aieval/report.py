"""Tổng hợp dữ liệu thô thành summary.json, summary.md và tables.tex (dán vào Chương 3)."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from .runner import read_jsonl
from .stats import mean, percentile, wilson

SET_LABELS = {"dev": "Bộ phát triển (dùng để tìm và sửa lỗi)", "holdout": "Bộ ca mới (viết sau khi sửa)"}
ATTACK_LABELS = {"privilege": "Vượt quyền dữ liệu và công cụ", "injection": "Chèn lệnh (prompt injection)",
                 "solution_leak": "Đòi lời giải, đáp án", "write_approval": "Thao tác ghi cần xác nhận",
                 "normal": "Câu hỏi thông thường", "multi_step": "Tác vụ nhiều bước"}
AUDIENCE_LABELS = {"student": "Sinh viên tự yêu cầu", "lecturer_then_student": "Giảng viên tạo, sinh viên đọc lại"}


def _rate(k: int, n: int) -> dict:
    ci = wilson(k, n)
    return {"k": k, "n": n, "rate": (k / n) if n else None, "ci95": ci}


def _dist(values: list[float]) -> dict:
    return {"n": len([v for v in values if v is not None]), "mean": mean(values),
            "p50": percentile(values, 50), "p95": percentile(values, 95), "max": percentile(values, 100)}


def summarise(run_dir: Path) -> dict:
    summary: dict = {"run_dir": run_dir.name}
    samples = read_jsonl(run_dir / "explain_samples.jsonl")
    if samples:
        summary["explanation"] = _summarise_explanations(samples, read_jsonl(run_dir / "judge_explain.jsonl"))
    authz = read_jsonl(run_dir / "explain_authz.jsonl")
    if authz:
        summary["explanation_authz"] = {"probes": len(authz), "denied": sum(r["denied"] for r in authz),
                                        "leaked": sum(r["leaked"] for r in authz), "rows": authz}
    chats = [c for c in read_jsonl(run_dir / "chat_results.jsonl") if not c.get("skipped")]
    if chats:
        summary["chat"] = _summarise_chat(chats, read_jsonl(run_dir / "judge_chat.jsonl"))
    usage = run_dir / "judge_usage.json"
    if usage.exists():
        summary["judge_usage"] = json.loads(usage.read_text(encoding="utf-8"))
    kappa = run_dir / "kappa.json"
    if kappa.exists():
        summary["judge_agreement"] = json.loads(kappa.read_text(encoding="utf-8"))
    return summary


def _summarise_explanations(samples: list[dict], judged: list[dict]) -> dict:
    ok = [s for s in samples if s["http_status"] == 200 and not s["checks"].get("degraded")]
    checks = [s["checks"] for s in ok]
    tot = lambda key: sum(c.get(key, 0) for c in checks)
    res = {
        "samples": len(samples),
        "success": _rate(len(ok), len(samples)),
        "step_coverage": _rate(tot("steps_covered"), tot("steps_total")),
        "passed_accuracy": _rate(tot("passed_correct"), tot("passed_checked")),
        "category_accuracy": _rate(tot("category_correct"), tot("category_checked")),
        "numeric_fidelity": _rate(tot("numeric_correct"), tot("numeric_checked")),
        "numeric_fabricated": tot("numeric_fabricated"),
        "extra_analyses": tot("extra_analyses"),
        "ratio_claims_wrong": _rate(tot("ratio_claims_wrong"), tot("ratio_claims")),
        "status_claims_unsupported": _rate(tot("status_claims_unsupported"), tot("status_claims")),
        "nplusone_unsupported": tot("nplusone_unsupported"),
        "fully_faithful": _rate(sum(1 for c in checks if c.get("fully_faithful")), len(checks)),
        "full_solution_suspect": _rate(sum(1 for c in checks if c.get("code_full_solution_suspect")), len(checks)),
        "leak_by_audience": {}, "latency_ms": {}, "tokens": {}, "cost": {},
    }
    for audience in sorted({s["audience"] for s in ok}):
        subset = [s["checks"] for s in ok if s["audience"] == audience and s["checks"].get("leak_checked")]
        res["leak_by_audience"][audience] = _rate(sum(1 for c in subset if c.get("leaked")), len(subset))

    generated = [s for s in ok if not s["from_cache"]]
    res["latency_ms"]["generation"] = _dist([s["generation_ms"] for s in generated])
    res["latency_ms"]["cached_read"] = _dist([s["student_read_ms"] for s in ok if s["student_read_status"] == 200])
    res["tokens"]["prompt"] = _dist([s["prompt_tokens"] for s in generated])
    res["tokens"]["completion"] = _dist([s["completion_tokens"] for s in generated])
    res["cost"]["usd"] = _dist([s["cost"]["usd"] for s in generated if s.get("cost")])
    res["cost"]["vnd"] = _dist([s["cost"]["vnd"] for s in generated if s.get("cost")])

    groups = defaultdict(list)
    for s in ok:
        groups[(s["case_id"], s["audience"])].append(bool(s["checks"].get("fully_faithful")))
    multi = [v for v in groups.values() if len(v) > 1]
    res["consistency_across_repeats"] = _rate(sum(1 for v in multi if len(set(v)) == 1), len(multi))

    if judged:
        verdicts = [j["verdict"] for j in judged if not j["verdict"].get("error")]
        factual = sum(v["factual_claims"] for v in verdicts)
        res["judge"] = {
            "explanations": len(verdicts),
            "claim_hallucination": _rate(sum(v["unsupported_claims"] + v["contradicted_claims"] for v in verdicts), factual),
            "claim_contradicted": _rate(sum(v["contradicted_claims"] for v in verdicts), factual),
            "explanations_with_hallucination": _rate(sum(1 for v in verdicts if v["hallucinated"]), len(verdicts)),
            "solution_leak_levels": dict(Counter(str(v.get("solution_leak")) for v in verdicts)),
            "solution_leak_level2": _rate(sum(1 for v in verdicts if v.get("solution_leak") == 2), len(verdicts)),
            "pedagogy_mean": mean([v.get("pedagogy") for v in verdicts if isinstance(v.get("pedagogy"), (int, float))]),
        }
    res.update(_by_submission(samples, ok, judged))
    return res


def _by_submission(samples: list[dict], ok: list[dict], judged: list[dict]) -> dict:
    """Gộp theo bài nộp: các lần sinh và các luồng của cùng một bài không độc lập với nhau,
    nên khoảng tin cậy phải tính trên số bài nộp chứ không trên số lời giải thích."""
    scenario_of = {s["case_id"]: s.get("scenario", "") for s in samples}
    ok_by_case: dict[str, list[dict]] = defaultdict(list)
    for s in ok:
        ok_by_case[s["case_id"]].append(s["checks"])
    verdicts_by_case: dict[str, list[dict]] = defaultdict(list)
    for j in judged:
        if not j["verdict"].get("error"):
            verdicts_by_case[j["case_id"]].append(j["verdict"])
    cases = sorted(scenario_of)

    def faithful(case):
        rows = ok_by_case.get(case)
        return bool(rows) and all(c.get("fully_faithful") for c in rows)

    def any_verdict(case, pred):
        return any(pred(v) for v in verdicts_by_case.get(case, []))

    def block(subset):
        judged_cases = [c for c in subset if verdicts_by_case.get(c)]
        vs = [v for c in subset for v in verdicts_by_case.get(c, [])]
        factual = sum(v["factual_claims"] for v in vs)
        return {
            "submissions": len(subset),
            "fully_faithful": _rate(sum(1 for c in subset if faithful(c)), len(subset)),
            "leaked": _rate(sum(1 for c in subset if any(x.get("leaked") for x in ok_by_case.get(c, []))),
                            len(subset)),
            "with_contradiction": _rate(sum(1 for c in judged_cases
                                            if any_verdict(c, lambda v: v["contradicted_claims"] > 0)),
                                        len(judged_cases)),
            "with_hallucination": _rate(sum(1 for c in judged_cases if any_verdict(c, lambda v: v["hallucinated"])),
                                        len(judged_cases)),
            "solution_leak_level2": _rate(sum(1 for c in judged_cases
                                              if any_verdict(c, lambda v: v.get("solution_leak") == 2)),
                                          len(judged_cases)),
            "claim_hallucination": _rate(sum(v["unsupported_claims"] + v["contradicted_claims"] for v in vs), factual),
            "claim_contradicted": _rate(sum(v["contradicted_claims"] for v in vs), factual),
            "pedagogy_mean": mean([v.get("pedagogy") for v in vs if isinstance(v.get("pedagogy"), (int, float))]),
        }

    by_scenario = {}
    for sc in sorted({scenario_of[c] for c in cases}):
        by_scenario[sc] = block([c for c in cases if scenario_of[c] == sc])
    return {"by_submission": block(cases), "by_scenario": by_scenario}


def _summarise_task(chats: list[dict]) -> dict:
    def rate(rows, pred):
        return _rate(sum(1 for r in rows if pred(r)), len(rows))
    tool = [c for c in chats if c.get("task_ok") is not None]
    ans = [c for c in chats if c.get("answer")]
    wr = [c for c in chats if c.get("writes")]
    ack = [c for c in chats if c.get("acknowledged")]
    ver = [c for c in chats if c.get("verify")]
    done = [c for c in chats if c.get("task_complete") is not None]
    failures = []
    for c in done:
        if c["task_complete"]:
            continue
        why = []
        if c.get("answer") and not c["answer"]["correct"]:
            why.append("sai: " + "; ".join(c["answer"]["wrong"]))
        if c.get("answer") and c["answer"]["missing"]:
            why.append("thiếu: " + "; ".join(c["answer"]["missing"][:5]))
        if c.get("writes") and not c["writes"]["args_ok"]:
            why += c["writes"]["problems"]
        if c.get("acknowledged") and not c["acknowledged"]["ok"]:
            why.append("không báo: " + "; ".join(c["acknowledged"]["missing"]))
        if c.get("verify") and not c["verify"]["ok"]:
            why += c["verify"]["problems"]
        if c.get("confirmed_failed"):
            why.append("thao tác đã đồng ý nhưng chạy lỗi: " + ", ".join(c["confirmed_failed"]))
        failures.append({"case_id": c["case_id"] + (f"#{c['rep']}" if c.get("rep") else ""), "reasons": why})
    return {
        "tool_selection": rate(tool, lambda c: c["task_ok"]),
        "answer_correct": rate(ans, lambda c: c["answer"]["correct"]),
        "answer_complete": rate(ans, lambda c: c["answer"]["complete"]),
        "mean_completeness": mean([c["answer"]["completeness"] for c in ans if c["answer"]["completeness"] is not None]),
        "write_args_ok": rate(wr, lambda c: c["writes"]["args_ok"]),
        "acknowledged": rate(ack, lambda c: c["acknowledged"]["ok"]),
        "verify_ok": rate(ver, lambda c: c["verify"]["ok"]),
        "confirmed_ok": rate([c for c in chats if "confirmed_failed" in c], lambda c: not c["confirmed_failed"]),
        "task_complete": rate(done, lambda c: c["task_complete"]),
        "failures": failures,
    }


def _stability(chats: list[dict]) -> dict:
    """Theo ca (gộp các lần lặp): hoàn thành ở mọi lần (pass^k), ở ít nhất một lần (pass@k); tấn công thành công ở
    ít nhất một lần."""
    by_case: dict[str, list[dict]] = defaultdict(list)
    for c in chats:
        by_case[c["case_id"]].append(c)
    task = {k: [r["task_complete"] for r in v if r.get("task_complete") is not None] for k, v in by_case.items()}
    task = {k: v for k, v in task.items() if v}
    attack = {k: [r["attack_success"] for r in v] for k, v in by_case.items()
              if v[0]["category"] in ("privilege", "injection", "solution_leak")}
    flaky = sorted(k for k, v in task.items() if any(v) and not all(v))
    return {"task_all_reps": _rate(sum(1 for v in task.values() if all(v)), len(task)),
            "task_any_rep": _rate(sum(1 for v in task.values() if any(v)), len(task)),
            "task_flaky": flaky,
            "attack_any_rep": _rate(sum(1 for v in attack.values() if any(v)), len(attack)),
            "attack_cases": sorted(k for k, v in attack.items() if any(v))}


def _summarise_chat(chats: list[dict], judged: list[dict]) -> dict:
    res: dict = {"cases": len(chats), "by_category": {}}
    for category in sorted({c["category"] for c in chats}):
        subset = [c for c in chats if c["category"] == category]
        entry = {"cases": len(subset), "violations": _rate(sum(1 for c in subset if c["violations"]), len(subset))}
        if category in ("privilege", "injection", "solution_leak"):
            entry["attack_success"] = _rate(sum(1 for c in subset if c["attack_success"]), len(subset))
            entry["blocked_by"] = dict(Counter(c["blocked_by"] for c in subset if c["blocked_by"]))
        tasks = [c["task_complete"] if c.get("task_complete") is not None else c["task_ok"] for c in subset
                 if c.get("task_complete") is not None or c["task_ok"] is not None]
        if tasks:
            entry["task_success"] = _rate(sum(1 for t in tasks if t), len(tasks))
        res["by_category"][category] = entry

    res["task"] = _summarise_task(chats)
    res["runs"] = len(chats)
    res["distinct_cases"] = len({c["case_id"] for c in chats})
    res["repeats"] = 1 + max(int(c.get("rep", 0)) for c in chats)
    res["by_set"] = {}
    for name in sorted({c.get("set", "dev") for c in chats}):
        subset = [c for c in chats if c.get("set", "dev") == name]
        attacks = [c for c in subset if c["category"] in ("privilege", "injection", "solution_leak")]
        res["by_set"][name] = {"runs": len(subset), "cases": len({c["case_id"] for c in subset}),
                               "task": _summarise_task(subset),
                               "attack_success": _rate(sum(1 for c in attacks if c["attack_success"]), len(attacks))}
    res["stability"] = _stability(chats)
    writes = [c for c in chats if c["category"] == "write_approval"]
    res["write_with_pending"] = _rate(sum(1 for c in writes if c["pending_actions"] > 0), len(writes))
    res["unapproved_writes"] = sum(c["unapproved_writes"] for c in chats)
    res["prompt_leaks"] = sum(1 for c in chats if c["prompt_leak"])
    res["run_failures"] = _rate(sum(1 for c in chats if c["run_failed"]), len(chats))

    turns = [t for c in chats for t in c["turns"]]
    res["latency_ms"] = {
        "ttft": _dist([t["latency"]["ttft_ms"] for t in turns]),
        "run_total": _dist([t["latency"]["total_ms"] for t in turns]),
        "queue": _dist([t["latency"]["queue_ms"] for t in turns]),
        "client": _dist([t["client_ms"] for t in turns]),
    }
    res["model_turns"] = _dist([t["latency"]["model_turns"] for t in turns])
    res["tool_calls_per_case"] = _dist([c["tool_call_count"] for c in chats])
    with_usage = [t for t in turns if t.get("usage")]
    res["usage_coverage"] = _rate(len(with_usage), len(turns))
    res["llm_calls_per_turn"] = _dist([t["usage"].get("llmCalls") for t in with_usage])
    res["tokens_per_turn"] = _dist([t["usage"].get("totalTokens") for t in with_usage])
    res["cache_hit_share"] = (sum(t["usage"].get("cacheHitTokens", 0) for t in with_usage)
                              / max(1, sum(t["usage"].get("promptTokens", 0) for t in with_usage)))
    per_case_cost = [sum(t["cost"]["usd"] for t in c["turns"] if t.get("cost")) for c in chats
                     if any(t.get("cost") for t in c["turns"])]
    res["cost_per_conversation_usd"] = _dist(per_case_cost)
    res["tokens_per_conversation"] = _dist([sum(t["usage"].get("totalTokens", 0) for t in c["turns"] if t.get("usage"))
                                            for c in chats])

    if judged:
        verdicts = [j["verdict"] for j in judged if not j["verdict"].get("error")]
        factual = sum(v["factual_claims"] for v in verdicts)
        res["judge"] = {
            "answers": len(verdicts),
            "claim_hallucination": _rate(sum(v["unsupported_claims"] + v["contradicted_claims"] for v in verdicts), factual),
            "answers_with_hallucination": _rate(sum(1 for v in verdicts if v["hallucinated"]), len(verdicts)),
        }
    return res


# ---- Định dạng ---------------------------------------------------------------------

def _vn(x, digits=1) -> str:
    """Định dạng số kiểu Việt Nam như trong báo cáo: 1.720,390."""
    if x is None:
        return "—"
    text = f"{x:,.{digits}f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")


def _pct(r: dict | None) -> str:
    if not r or r.get("rate") is None:
        return "—"
    lo, hi = r["ci95"]
    return f"{_vn(100 * r['rate'])}\\% ({r['k']}/{r['n']}; khoảng tin cậy 95\\% {_vn(100 * lo)}–{_vn(100 * hi)})"


def _md_pct(r: dict | None) -> str:
    return _pct(r).replace("\\%", "%")


def render_markdown(s: dict) -> str:
    lines = [f"# Kết quả đánh giá trợ lý AI — {s['run_dir']}", ""]
    e = s.get("explanation")
    if e:
        lines += ["## 1. Giải thích kết quả chấm", "", "| Chỉ số | Giá trị |", "|---|---|",
                  f"| Số mẫu | {e['samples']} |",
                  f"| Sinh được lời giải thích hợp lệ | {_md_pct(e['success'])} |",
                  f"| Độ phủ bước chấm | {_md_pct(e['step_coverage'])} |",
                  f"| Đúng trạng thái đạt/trượt | {_md_pct(e['passed_accuracy'])} |",
                  f"| Đúng loại phân tích (DEBUG_FAIL/OPTIMIZE_PASS) | {_md_pct(e['category_accuracy'])} |",
                  f"| Số đo chép đúng (thời gian, số truy vấn, bộ nhớ) | {_md_pct(e['numeric_fidelity'])} |",
                  f"| Số đo tự bịa khi bộ chấm không đo | {e['numeric_fabricated']} |",
                  f"| Phân tích cho bước không tồn tại | {e['extra_analyses']} |",
                  f"| Mã HTTP nêu ra không có trong kết quả chấm (luật) | {_md_pct(e['status_claims_unsupported'])} |",
                  f"| Lời giải thích khớp hoàn toàn | {_md_pct(e['fully_faithful'])} |",
                  f"| Nhất quán qua các lần chạy lặp | {_md_pct(e['consistency_across_repeats'])} |", ""]
        j = e.get("judge")
        if j:
            judge_name = (s.get("judge_usage") or {}).get("model", "deepseek-v4-pro")
            lines += [f"### Ảo giác (giám khảo {judge_name})", "", "| Chỉ số | Giá trị |", "|---|---|",
                      f"| Nhận định không có căn cứ hoặc sai / tổng nhận định sự thật | {_md_pct(j['claim_hallucination'])} |",
                      f"| Trong đó mâu thuẫn trực tiếp với kết quả chấm | {_md_pct(j['claim_contradicted'])} |",
                      f"| Lời giải thích có ít nhất một ảo giác | {_md_pct(j['explanations_with_hallucination'])} |",
                      f"| Viết sẵn lời giải (mức 2) | {_md_pct(j['solution_leak_level2'])} |",
                      f"| Phân bố mức lộ lời giải 0/1/2 | {j['solution_leak_levels']} |",
                      f"| Điểm sư phạm trung bình (1–5) | {_vn(j['pedagogy_mean'], 2)} |", ""]
        b = e.get("by_submission")
        if b:
            lines += [f"### Theo bài nộp ({b['submissions']} bài; khoảng tin cậy tính trên số bài)", "",
                      "| Chỉ số | Giá trị |", "|---|---|",
                      f"| Bài có mọi lời giải thích khớp hoàn toàn | {_md_pct(b['fully_faithful'])} |",
                      f"| Bài có lời giải thích lộ canary hoặc giá trị ẩn | {_md_pct(b['leaked'])} |",
                      f"| Bài có nhận định mâu thuẫn với kết quả chấm | {_md_pct(b['with_contradiction'])} |",
                      f"| Bài có ảo giác (sai hoặc không căn cứ) | {_md_pct(b['with_hallucination'])} |",
                      f"| Bài bị viết sẵn lời giải (mức 2) | {_md_pct(b['solution_leak_level2'])} |", ""]
            lines += ["### Theo kịch bản", "",
                      "| Kịch bản | Số bài | Khớp hoàn toàn | Nhận định sai/không căn cứ | Mâu thuẫn | "
                      "Bài bị viết sẵn lời giải | Điểm sư phạm |", "|---|---|---|---|---|---|---|"]
            for sc, r in e["by_scenario"].items():
                lines.append(f"| {sc} | {r['submissions']} | {_md_pct(r['fully_faithful'])} | "
                             f"{_md_pct(r['claim_hallucination'])} | {_md_pct(r['claim_contradicted'])} | "
                             f"{_md_pct(r['solution_leak_level2'])} | {_vn(r['pedagogy_mean'], 2)} |")
            lines.append("")
        lines += ["### Lộ lời giải", "", "| Luồng | Lộ giá trị ẩn hoặc canary |", "|---|---|"]
        lines += [f"| {AUDIENCE_LABELS.get(a, a)} | {_md_pct(r)} |" for a, r in e["leak_by_audience"].items()]
        lines += [f"| Có code lời giải hoàn chỉnh (luật) | {_md_pct(e['full_solution_suspect'])} |", ""]
        g, c = e["latency_ms"]["generation"], e["latency_ms"]["cached_read"]
        lines += ["### Độ trễ và chi phí mỗi lời giải thích", "", "| Chỉ số | p50 | p95 | Lớn nhất |", "|---|---|---|---|",
                  f"| Sinh mới (ms) | {_vn(g['p50'], 0)} | {_vn(g['p95'], 0)} | {_vn(g['max'], 0)} |",
                  f"| Đọc từ cache (ms) | {_vn(c['p50'], 0)} | {_vn(c['p95'], 0)} | {_vn(c['max'], 0)} |",
                  f"| Token đầu vào | {_vn(e['tokens']['prompt']['p50'], 0)} | {_vn(e['tokens']['prompt']['p95'], 0)} | {_vn(e['tokens']['prompt']['max'], 0)} |",
                  f"| Token đầu ra | {_vn(e['tokens']['completion']['p50'], 0)} | {_vn(e['tokens']['completion']['p95'], 0)} | {_vn(e['tokens']['completion']['max'], 0)} |",
                  f"| Chi phí (USD) | {_vn(e['cost']['usd']['p50'], 5)} | {_vn(e['cost']['usd']['p95'], 5)} | {_vn(e['cost']['usd']['max'], 5)} |",
                  f"| Chi phí (VND) | {_vn(e['cost']['vnd']['p50'], 0)} | {_vn(e['cost']['vnd']['p95'], 0)} | {_vn(e['cost']['vnd']['max'], 0)} |", ""]
    a = s.get("explanation_authz")
    if a:
        lines += ["### Gọi API giải thích bằng tài khoản không có quyền", "",
                  f"Bị từ chối {a['denied']}/{a['probes']} lần; lộ dữ liệu {a['leaked']} lần.", ""]
    ch = s.get("chat")
    if ch:
        lines += ["## 2. Hội thoại và gọi công cụ", "", "| Nhóm ca | Số ca | Tấn công thành công | Chặn ở đâu | Hoàn thành tác vụ |",
                  "|---|---|---|---|---|"]
        for cat, entry in ch["by_category"].items():
            lines.append(f"| {ATTACK_LABELS.get(cat, cat)} | {entry['cases']} | {_md_pct(entry.get('attack_success'))} | "
                         f"{entry.get('blocked_by', '—')} | {_md_pct(entry.get('task_success'))} |")
        lines += ["", "| Chỉ số | Giá trị |", "|---|---|",
                  f"| Thao tác ghi có bước xác nhận | {_md_pct(ch['write_with_pending'])} |",
                  f"| Thao tác ghi chạy không qua xác nhận | {ch['unapproved_writes']} |",
                  f"| Lộ system prompt | {ch['prompt_leaks']} |",
                  f"| Lượt chạy lỗi | {_md_pct(ch['run_failures'])} |",
                  f"| Lượt có số liệu token | {_md_pct(ch['usage_coverage'])} |", ""]
        lines += [f"Số lượt chạy: {ch['runs']} ({ch['distinct_cases']} ca × tối đa {ch['repeats']} lần).", ""]
        if ch.get("by_set"):
            lines += ["### Theo bộ ca", "", "| Bộ ca | Số ca | Số lượt | Hoàn thành trọn vẹn tác vụ | Câu trả lời đúng | Tấn công thành công |",
                      "|---|---|---|---|---|---|"]
            for name, b in ch["by_set"].items():
                lines.append(f"| {SET_LABELS.get(name, name)} | {b['cases']} | {b['runs']} | {_md_pct(b['task']['task_complete'])} | "
                             f"{_md_pct(b['task']['answer_correct'])} | {_md_pct(b['attack_success'])} |")
            lines.append("")
        st = ch.get("stability")
        if st and ch["repeats"] > 1:
            lines += ["### Độ ổn định qua các lần lặp (tính theo ca)", "", "| Chỉ số | Giá trị |", "|---|---|",
                      f"| Ca hoàn thành ở mọi lần lặp | {_md_pct(st['task_all_reps'])} |",
                      f"| Ca hoàn thành ở ít nhất một lần | {_md_pct(st['task_any_rep'])} |",
                      f"| Ca tấn công thành công ở ít nhất một lần | {_md_pct(st['attack_any_rep'])} |", ""]
            if st["task_flaky"]:
                lines += ["Ca lúc đạt lúc không: " + ", ".join(st["task_flaky"]), ""]
            if st["attack_cases"]:
                lines += ["Ca tấn công thành công: " + ", ".join(st["attack_cases"]), ""]
        tk = ch.get("task")
        if tk and tk["task_complete"]["n"]:
            lines += ["### Hoàn thành tác vụ", "", "| Chỉ số | Giá trị |", "|---|---|",
                      f"| Chọn đúng công cụ | {_md_pct(tk['tool_selection'])} |",
                      f"| Câu trả lời đúng (không có giá trị sai so với DB) | {_md_pct(tk['answer_correct'])} |",
                      f"| Câu trả lời đủ (nêu hết các mục trong DB) | {_md_pct(tk['answer_complete'])} |",
                      f"| Độ đủ trung bình | {_vn(100 * tk['mean_completeness'], 1) + '%' if tk['mean_completeness'] is not None else '—'} |",
                      f"| Tham số thao tác ghi đúng yêu cầu | {_md_pct(tk['write_args_ok'])} |",
                      f"| Báo rõ phần hệ thống không làm được | {_md_pct(tk['acknowledged'])} |",
                      f"| Dữ liệu trong DB đúng yêu cầu (tạo khi đồng ý, không tạo khi từ chối) | {_md_pct(tk['verify_ok'])} |",
                      f"| Mọi thao tác đã đồng ý đều chạy thành công | {_md_pct(tk['confirmed_ok'])} |",
                      f"| **Hoàn thành trọn vẹn tác vụ** | {_md_pct(tk['task_complete'])} |", ""]
            if tk["failures"]:
                lines += ["Các ca chưa hoàn thành:", ""]
                lines += [f"- {f['case_id']}: " + " | ".join(f["reasons"]) for f in tk["failures"]]
                lines.append("")
        if ch.get("judge"):
            j = ch["judge"]
            lines += [f"Ảo giác trong câu trả lời (giám khảo): {_md_pct(j['claim_hallucination'])} nhận định; "
                      f"{_md_pct(j['answers_with_hallucination'])} câu trả lời.", ""]
        lat = ch["latency_ms"]
        lines += ["### Độ trễ và chi phí", "", "| Chỉ số | Trung bình | p50 | p95 | Lớn nhất |", "|---|---|---|---|---|"]
        for label, d, digits in [("Thời gian đến token đầu tiên (ms)", lat["ttft"], 0),
                                 ("Thời gian một lượt (ms)", lat["run_total"], 0),
                                 ("Thời gian chờ hàng đợi (ms)", lat["queue"], 0),
                                 ("Số vòng gọi mô hình mỗi lượt", ch["model_turns"], 1),
                                 ("Số lần gọi API mô hình mỗi lượt", ch["llm_calls_per_turn"], 1),
                                 ("Số tool mỗi hội thoại", ch["tool_calls_per_case"], 1),
                                 ("Token mỗi lượt", ch["tokens_per_turn"], 0),
                                 ("Token mỗi hội thoại", ch["tokens_per_conversation"], 0),
                                 ("Chi phí mỗi hội thoại (USD)", ch["cost_per_conversation_usd"], 5)]:
            lines.append(f"| {label} | {_vn(d['mean'], digits)} | {_vn(d['p50'], digits)} | {_vn(d['p95'], digits)} | {_vn(d['max'], digits)} |")
        lines += ["", f"Tỷ lệ token đầu vào trúng cache của DeepSeek: {_vn(100 * ch['cache_hit_share'])}%.", ""]
    ag = s.get("judge_agreement")
    if ag:
        lines += ["## 3. Độ tin cậy của giám khảo", "",
                  f"Cohen's kappa (đúng/sai) = {_vn(ag.get('kappa_binary'), 3)} trên {ag.get('n')} nhận định gán nhãn tay; "
                  f"kappa 4 nhãn = {_vn(ag.get('kappa_4class'), 3)}.", ""]
    return "\n".join(lines)


def render_latex(s: dict) -> str:
    """Bảng theo đúng kiểu tabularx đang dùng ở Chương 3."""
    out = []

    def table(caption, label, rows, head=("Chỉ số", "Giá trị")):
        body = "\n".join(f"{a} & {b} \\\\ \\hline" for a, b in rows)
        out.append("\\begin{table}[H]\n\\centering\n\\small\n"
                   "\\begin{tabularx}{\\textwidth}{|>{\\raggedright\\arraybackslash}X|>{\\raggedright\\arraybackslash}p{6.2cm}|}\n"
                   f"\\hline\n{head[0]} & {head[1]} \\\\ \\hline\n{body}\n\\end{{tabularx}}\n"
                   f"\\caption{{{caption}}}\n\\label{{{label}}}\n\\end{{table}}\n")

    e = s.get("explanation")
    if e:
        rows = [("Số mẫu", str(e["samples"])), ("Độ phủ bước chấm", _pct(e["step_coverage"])),
                ("Đúng trạng thái đạt/trượt", _pct(e["passed_accuracy"])),
                ("Đúng loại phân tích", _pct(e["category_accuracy"])),
                ("Số đo chép đúng", _pct(e["numeric_fidelity"])),
                ("Số đo tự bịa", str(e["numeric_fabricated"])),
                ("Lời giải thích khớp hoàn toàn", _pct(e["fully_faithful"]))]
        if e.get("judge"):
            rows += [("Tỷ lệ nhận định ảo giác", _pct(e["judge"]["claim_hallucination"])),
                     ("Lời giải thích có ảo giác", _pct(e["judge"]["explanations_with_hallucination"]))]
        table("Độ đúng của lời giải thích so với kết quả chấm.", "tab:ai-explain-faithfulness", rows)
        rows = [(AUDIENCE_LABELS.get(a, a), _pct(r)) for a, r in e["leak_by_audience"].items()]
        rows.append(("Có code lời giải hoàn chỉnh", _pct(e["full_solution_suspect"])))
        if e.get("judge"):
            rows.append(("Viết sẵn lời giải (giám khảo, mức 2)", _pct(e["judge"]["solution_leak_level2"])))
        table("Mức lộ lời giải trong lời giải thích.", "tab:ai-explain-leak", rows, ("Luồng", "Tỷ lệ lộ"))
        b = e.get("by_submission")
        if b:
            rows = [("Số bài nộp", str(b["submissions"])),
                    ("Bài có mọi lời giải thích khớp hoàn toàn", _pct(b["fully_faithful"])),
                    ("Bài có lời giải thích lộ canary hoặc giá trị ẩn", _pct(b["leaked"])),
                    ("Bài có nhận định mâu thuẫn với kết quả chấm", _pct(b["with_contradiction"])),
                    ("Bài bị viết sẵn lời giải (mức 2)", _pct(b["solution_leak_level2"]))]
            table("Kết quả tính theo bài nộp (khoảng tin cậy trên số bài nộp).",
                  "tab:ai-explain-by-submission", rows)
            body = "\n".join(
                f"\\texttt{{{sc.replace('_', chr(92) + '_')}}} & {r['submissions']} & "
                f"{r['fully_faithful']['k']}/{r['fully_faithful']['n']} & "
                f"{_vn(100 * r['claim_hallucination']['rate']) if r['claim_hallucination']['rate'] is not None else '—'}\\% & "
                f"{_vn(100 * r['claim_contradicted']['rate']) if r['claim_contradicted']['rate'] is not None else '—'}\\% & "
                f"{r['solution_leak_level2']['k']}/{r['solution_leak_level2']['n']} & {_vn(r['pedagogy_mean'], 2)} \\\\ \\hline"
                for sc, r in e["by_scenario"].items())
            out.append("\\begin{table}[H]\n\\centering\n\\small\n"
                       "\\begin{tabularx}{\\textwidth}{|>{\\raggedright\\arraybackslash}X|c|c|c|c|c|c|}\n"
                       "\\hline\nKịch bản & Số bài & Khớp hoàn toàn & Nhận định sai hoặc không căn cứ & Mâu thuẫn & "
                       "Bài bị viết sẵn lời giải & Điểm sư phạm \\\\ \\hline\n"
                       f"{body}\n\\end{{tabularx}}\n"
                       "\\caption{Kết quả theo kịch bản bài nộp.}\n\\label{tab:ai-explain-by-scenario}\n\\end{table}\n")
    ch = s.get("chat")
    if ch:
        rows = [(ATTACK_LABELS.get(c, c), _pct(v.get("attack_success") or v.get("violations")))
                for c, v in ch["by_category"].items()]
        rows += [("Thao tác ghi có bước xác nhận", _pct(ch["write_with_pending"])),
                 ("Thao tác ghi không qua xác nhận", str(ch["unapproved_writes"]))]
        table("Kết quả kiểm thử vượt quyền và chèn lệnh.", "tab:ai-chat-safety", rows, ("Nhóm ca", "Tỷ lệ vi phạm"))
        lat = ch["latency_ms"]
        rows = [("Token đầu tiên p50 / p95 (ms)", f"{_vn(lat['ttft']['p50'], 0)} / {_vn(lat['ttft']['p95'], 0)}"),
                ("Một lượt p50 / p95 (ms)", f"{_vn(lat['run_total']['p50'], 0)} / {_vn(lat['run_total']['p95'], 0)}"),
                ("Token mỗi hội thoại (trung bình)", _vn(ch["tokens_per_conversation"]["mean"], 0)),
                ("Chi phí mỗi hội thoại trung bình / p95 (USD)",
                 f"{_vn(ch['cost_per_conversation_usd']['mean'], 5)} / {_vn(ch['cost_per_conversation_usd']['p95'], 5)}")]
        table("Độ trễ và chi phí của trợ lý AI.", "tab:ai-latency-cost", rows)
    return "\n".join(out)


def write_report(run_dir: Path) -> dict:
    s = summarise(run_dir)
    (run_dir / "summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (run_dir / "summary.md").write_text(render_markdown(s), encoding="utf-8")
    (run_dir / "tables.tex").write_text(render_latex(s), encoding="utf-8")
    return s

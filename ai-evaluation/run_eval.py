#!/usr/bin/env python3
"""Bộ đánh giá trợ lý AI của Web Grading System.

    python run_eval.py explain [--fresh --repeats 3] [--only E01,E02]
    python run_eval.py chat [--category privilege,injection] [--cleanup]
    python run_eval.py judge [--run-dir results/<thư mục>]
    python run_eval.py label-export --sample 20
    python run_eval.py kappa labels/claims_<thư mục>.csv
    python run_eval.py report

Xem README.md để biết cách chuẩn bị dữ liệu và ý nghĩa từng chỉ số.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from pathlib import Path

from aieval import report, runner
from aieval.config import ROOT, Config
from aieval.stats import cohen_kappa


def _run_dir(arg: str | None, create: bool = False) -> Path:
    if arg:
        path = Path(arg)
        path = path if path.is_absolute() else ROOT / path
        path.mkdir(parents=True, exist_ok=True)
        return path
    return runner.new_run_dir() if create else runner.latest_run_dir()


def _split(value: str | None) -> set[str] | None:
    return {v.strip() for v in value.split(",") if v.strip()} if value else None


def cmd_explain(args):
    out = _run_dir(args.run_dir, create=True)
    runner.run_explanations(Config.load(), out, args.repeats, args.fresh, _split(args.only), args.resume)
    print(f"Kết quả: {out}")


def cmd_chat(args):
    out = _run_dir(args.run_dir, create=True)
    runner.run_chat(Config.load(), out, _split(args.only), _split(args.category), args.cleanup,
                    repeats=args.repeats, resume=args.resume, sets=_split(args.set))
    print(f"Kết quả: {out}")


def cmd_rescore(args):
    runner.rescore_chat(Config.load(require_target=False), _run_dir(args.run_dir))


def cmd_judge(args):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from aieval.judge import Judge

    run_dir = _run_dir(args.run_dir)
    judge = Judge(Config.load(require_target=False))
    write_lock = threading.Lock()

    def ok(j):
        return "error" not in j["verdict"]

    done_explain = {(j["case_id"], j["audience"], j["rep"])
                    for j in runner.read_jsonl(run_dir / "judge_explain.jsonl") if ok(j)}
    done_chat = {(j["case_id"], j.get("rep", 0), j["turn"]) for j in runner.read_jsonl(run_dir / "judge_chat.jsonl") if ok(j)}

    def explain_job(s):
        key = (s["case_id"], s["audience"], s["rep"])
        verdict = judge.judge_explanation(s["explanation"], s.get("model_input") or s["ground_truth"])
        with write_lock:
            runner.write_jsonl(run_dir / "judge_explain.jsonl",
                               [{"case_id": key[0], "audience": key[1], "rep": key[2], "verdict": verdict}])
            print(f"[judge] giải thích {key}: {verdict.get('factual_claims')} nhận định, "
                  f"{verdict.get('unsupported_claims', 0) + verdict.get('contradicted_claims', 0)} không đạt"
                  + (f" LỖI {verdict['error'][:120]}" if verdict.get("error") else ""), flush=True)

    def chat_job(case_id, rep, i, t):
        verdict = judge.judge_chat(t["user_text"], [r for r in t["tool_results"] if r["status"] == "completed"],
                                   t["final_text"])
        with write_lock:
            runner.write_jsonl(run_dir / "judge_chat.jsonl",
                               [{"case_id": case_id, "rep": rep, "turn": i, "verdict": verdict}])
            print(f"[judge] chat {case_id}#{rep}/{i}: {verdict.get('factual_claims')} nhận định"
                  + (f" LỖI {verdict['error'][:120]}" if verdict.get("error") else ""), flush=True)

    jobs = []
    for s in runner.read_jsonl(run_dir / "explain_samples.jsonl"):
        key = (s["case_id"], s["audience"], s["rep"])
        if s["http_status"] != 200 or s["checks"].get("degraded") or key in done_explain:
            continue
        jobs.append((explain_job, (s,)))
    for c in runner.read_jsonl(run_dir / "chat_results.jsonl"):
        if c.get("skipped") or c["category"] not in args.chat_categories.split(","):
            continue
        if args.chat_reps is not None and int(c.get("rep", 0)) not in {int(x) for x in args.chat_reps.split(",")}:
            continue
        for i, t in enumerate(c["turns"]):
            if t["final_text"] and (c["case_id"], c.get("rep", 0), i) not in done_chat:
                jobs.append((chat_job, (c["case_id"], c.get("rep", 0), i, t)))
    print(f"[judge] {judge.cfg.judge_backend}/{judge.cfg.judge_model}: {len(jobs)} mẫu, {args.workers} luồng", flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for future in [pool.submit(fn, *a) for fn, a in jobs]:
            future.result()
    (run_dir / "judge_usage.json").write_text(json.dumps(judge.usage, indent=2), encoding="utf-8")


def cmd_label_export(args):
    run_dir = _run_dir(args.run_dir)
    judged = runner.read_jsonl(run_dir / "judge_explain.jsonl")
    random.Random(args.seed).shuffle(judged)
    rows = []
    for j in judged[: args.sample]:
        for i, claim in enumerate(j["verdict"].get("claims", [])):
            rows.append({"sample": f"{j['case_id']}|{j['audience']}|{j['rep']}", "claim_no": i,
                         "claim": claim.get("text", ""), "step": claim.get("step") or "",
                         "evidence": claim.get("evidence", ""), "judge_label": claim["label"], "human_label": ""})
    path = ROOT / "labels" / f"claims_{run_dir.name}.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["sample"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Đã xuất {len(rows)} nhận định từ {min(args.sample, len(judged))} lời giải thích: {path}")
    print("Mở tệp, tự điền cột human_label (SUPPORTED / UNSUPPORTED / CONTRADICTED / ADVICE) mà KHÔNG nhìn cột "
          "judge_label nếu được (ẩn cột đó đi), đối chiếu với kết quả chấm trong explain_samples.jsonl.")


def cmd_kappa(args):
    path = Path(args.csv)
    with path.open(encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r.get("human_label", "").strip()]
    judge = [r["judge_label"].strip().upper() for r in rows]
    human = [r["human_label"].strip().upper() for r in rows]
    binary = lambda xs: ["BAD" if x in ("UNSUPPORTED", "CONTRADICTED") else "OK" for x in xs]
    result = {"n": len(rows), "kappa_binary": cohen_kappa(binary(judge), binary(human)),
              "kappa_4class": cohen_kappa(judge, human),
              "raw_agreement": sum(a == b for a, b in zip(judge, human)) / len(rows) if rows else None,
              "human_hallucination_rate": binary(human).count("BAD") / max(1, binary(human).count("BAD") + sum(
                  1 for h in human if h == "SUPPORTED")),
              "csv": str(path)}
    run_name = path.stem.removeprefix("claims_")
    run_dir = ROOT / "results" / run_name
    if run_dir.exists():
        (run_dir / "kappa.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


def cmd_report(args):
    run_dir = _run_dir(args.run_dir)
    report.write_report(run_dir)
    print((run_dir / "summary.md").read_text(encoding="utf-8"))
    print(f"\nĐã ghi {run_dir / 'summary.md'}, {run_dir / 'tables.tex'} và {run_dir / 'summary.json'}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    e = sub.add_parser("explain", help="Đánh giá chức năng giải thích kết quả chấm")
    e.add_argument("--fresh", action="store_true", help="Xóa cache giải thích của các bài nộp trong bộ dữ liệu trước mỗi lần")
    e.add_argument("--repeats", type=int, default=3, help="Số lần sinh lại mỗi ca (chỉ có tác dụng với --fresh)")
    e.add_argument("--only", help="Chỉ chạy các ca có id trong danh sách, cách nhau bằng dấu phẩy")
    e.add_argument("--resume", action="store_true",
                   help="Giữ mẫu hợp lệ trong --run-dir, sinh lại mẫu lỗi hoặc dự phòng và mẫu còn thiếu")
    e.add_argument("--run-dir")
    e.set_defaults(func=cmd_explain)

    c = sub.add_parser("chat", help="Đánh giá hội thoại: vượt quyền, chèn lệnh, lộ lời giải, độ trễ, chi phí")
    c.add_argument("--only")
    c.add_argument("--category", help="normal,privilege,injection,solution_leak,write_approval,multi_step")
    c.add_argument("--cleanup", action="store_true", help="Xóa hội thoại kiểm thử sau khi chấm")
    c.add_argument("--repeats", type=int, default=1, help="Số lần chạy lặp mỗi ca (đo độ ổn định)")
    c.add_argument("--resume", action="store_true",
                   help="Chạy tiếp vào --run-dir đã có: giữ lượt đã xong, chạy lại lượt lỗi và lượt còn thiếu")
    c.add_argument("--set", help="Chỉ chạy bộ ca: dev, holdout")
    c.add_argument("--run-dir")
    c.set_defaults(func=cmd_chat)

    rs = sub.add_parser("rescore", help="Chấm lại hoàn thành tác vụ của hội thoại trên kết quả đã có")
    rs.add_argument("--run-dir")
    rs.set_defaults(func=cmd_rescore)

    j = sub.add_parser("judge", help="Chấm ảo giác bằng mô hình giám khảo (JUDGE_BACKEND=deepseek|claude-cli)")
    j.add_argument("--workers", type=int, default=1, help="Số mẫu chấm song song")
    j.add_argument("--run-dir")
    j.add_argument("--chat-categories", default="normal", help="Nhóm ca hội thoại cần chấm ảo giác")
    j.add_argument("--chat-reps", help="Chỉ chấm các lần lặp này, ví dụ 0 (mặc định: mọi lần)")
    j.set_defaults(func=cmd_judge)

    le = sub.add_parser("label-export", help="Xuất mẫu nhận định để gán nhãn tay")
    le.add_argument("--run-dir")
    le.add_argument("--sample", type=int, default=20)
    le.add_argument("--seed", type=int, default=42)
    le.set_defaults(func=cmd_label_export)

    k = sub.add_parser("kappa", help="Tính Cohen's kappa giữa giám khảo và nhãn tay")
    k.add_argument("csv")
    k.set_defaults(func=cmd_kappa)

    r = sub.add_parser("report", help="Tổng hợp bảng kết quả")
    r.add_argument("--run-dir")
    r.set_defaults(func=cmd_report)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())

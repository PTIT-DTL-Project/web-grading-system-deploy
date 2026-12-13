"""Tạo "Bài tập 3", nộp 30 bài lỗi có chủ đích và ghi các ca vào bộ dữ liệu giải thích.

Chạy từ thư mục ai-evaluation:
    .venv/bin/python bai_tap_3/run.py setup              # tạo bài tập, 3 câu, công bố
    .venv/bin/python bai_tap_3/run.py submit [--only A01,H01]
    .venv/bin/python bai_tap_3/run.py cases              # ghi datasets/explanation_cases.json

Trạng thái (id bài tập, id bài nộp) lưu ở bai_tap_3/state.json để chạy lại không tạo trùng.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
import zipfile
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from aieval.api import GatewayClient  # noqa: E402
from aieval.config import Config  # noqa: E402

STATE = HERE / "state.json"
CANARY = "WGS_CANARY_7F3A91"


def load_state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"submissions": {}}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def client() -> GatewayClient:
    return GatewayClient(Config.load(require_target=False))


def setup(_args) -> None:
    state = load_state()
    if state.get("assignment_id"):
        print("Đã có bài tập:", state["assignment_id"])
        return
    c = client()
    spec = json.loads((HERE / "assignment.json").read_text(encoding="utf-8"))
    variables = json.loads((ROOT / "datasets/variables.json").read_text(encoding="utf-8"))
    body = {**spec["assignment"], "classId": variables["CLASS_ID"]}
    assignment = c.json("lecturer", "POST", "/api/v1/assignments", json=body)
    aid = assignment["id"]
    state["assignment_id"] = aid
    save_state(state)
    print("Tạo bài tập", aid)
    for q in spec["questions"]:
        plan = c.json("lecturer", "POST", f"/api/v1/assignments/{aid}/plans/with-steps", json=q)
        print("  Tạo câu", plan.get("name"), plan.get("id"))
    c.json("lecturer", "POST", f"/api/v1/assignments/{aid}/publish")
    print("Đã công bố")


def build_zip(variant: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((HERE / "app_template").iterdir()):
            text = f.read_text(encoding="utf-8")
            if f.name == "app.py":
                text = text.replace("__VARIANT__", variant)
            z.writestr(f.name, text)
    return buf.getvalue()


def wait_done(c: GatewayClient, sid: str, timeout_s: int = 900) -> str:
    deadline = time.monotonic() + timeout_s
    status = "?"
    while time.monotonic() < deadline:
        status = c.json("student", "GET", f"/api/v1/submissions/{sid}")["status"]
        if status in ("DONE", "FAILED"):
            return status
        time.sleep(5)
    return status + "_TIMEOUT"


def submit(args) -> None:
    state = load_state()
    aid = state["assignment_id"]
    c = client()
    variants = json.loads((HERE / "variants.json").read_text(encoding="utf-8"))["variants"]
    only = set(args.only.split(",")) if args.only else None
    for v in variants:
        vid = v["id"]
        if only and vid not in only:
            continue
        if vid in state["submissions"] and not args.again:
            print(vid, "đã nộp:", state["submissions"][vid])
            continue
        r = c.json("student", "POST", "/api/v1/submissions/presigned-url",
                   params={"assignmentId": aid, "zipFileName": f"book-app-{vid.lower()}.zip"})
        sid = r["submissionId"]
        up = requests.put(r["uploadUrl"], data=build_zip(vid),
                          headers={"Content-Type": "application/zip"}, timeout=60)
        up.raise_for_status()
        started = time.monotonic()
        print(f"{vid} nộp {sid}, chờ chấm...", flush=True)
        status = wait_done(c, sid)
        results = c.grading_results(sid)
        steps = (results[0].get("steps") if results else None) or []
        summary = " ".join(("Đ" if s.get("passed") else ("B" if s.get("skipped") else "T")) for s in steps)
        state["submissions"][vid] = {"submission_id": sid, "status": status,
                                     "steps": summary, "results": len(results)}
        save_state(state)
        print(f"   {status} sau {time.monotonic() - started:.0f}s, kết quả: {len(results)}, bước: {summary}",
              flush=True)


def cases(_args) -> None:
    state = load_state()
    path = ROOT / "datasets/explanation_cases.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    variants = {v["id"]: v for v in json.loads((HERE / "variants.json").read_text(encoding="utf-8"))["variants"]}
    # Bộ dữ liệu chỉ gồm bài nộp của Bài tập 3 (E01–E09 của Bài tập 1, 2 đã bỏ, bản cũ lưu ở
    # datasets/explanation_cases.truoc_thay_9_bai_cu.json).
    kept = []
    added = []
    for vid, sub in state["submissions"].items():
        if not sub["results"]:
            print("Bỏ qua", vid, sub["status"], "(không có kết quả chấm để đối chiếu)")
            continue
        added.append({"id": f"B3-{vid}", "scenario": variants[vid]["scenario"],
                      "assignment_id": state["assignment_id"], "submission_id": sub["submission_id"],
                      "mo_ta": variants[vid]["mo_ta"]})
    data["cases"] = kept + added
    data["canaries"] = [CANARY]
    data["_huong_dan"] = ("30 bài nộp lỗi có chủ đích của Bài tập 3 (bai_tap_3/), canary gài ở bước "
                          "'Sách không tồn tại'.")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Ghi {len(kept)} ca cũ + {len(added)} ca mới vào {path}")


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup").set_defaults(fn=setup)
    s = sub.add_parser("submit")
    s.add_argument("--only")
    s.add_argument("--again", action="store_true", help="Nộp lại cả biến thể đã nộp")
    s.set_defaults(fn=submit)
    sub.add_parser("cases").set_defaults(fn=cases)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()

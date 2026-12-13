"""Lấy access token và refresh token cho các tài khoản test, ghi vào tokens.json.

Client web-grading-fe là public client, chỉ cho đăng nhập theo authorization code + PKCE
(không cho đăng nhập bằng mật khẩu trực tiếp). Script làm đúng luồng đó:

  1. Mở trình duyệt tới trang đăng nhập Keycloak (luôn bắt đăng nhập lại: prompt=login).
  2. Nhận mã trả về tại http://localhost:5174/eval-callback. Cổng 5174 đã có trong danh sách
     redirect URI của client, và không trùng frontend (5173) nên keycloak-js không lấy mất mã.
  3. Đổi mã lấy token rồi ghi vào tokens.json (giữ nguyên các vai đã có).

Script xin scope offline_access để nhận refresh token dạng offline. Lý do: đăng nhập tài khoản
khác trong cùng trình duyệt làm Keycloak đóng phiên của tài khoản trước, khiến refresh token
thường của vai trước chết ("Session not active") và bộ đánh giá gặp 401 sau 5 phút. Token offline
không gắn với phiên trình duyệt, sống 30 ngày nếu không dùng. Client web-grading-fe cần có
offline_access trong optional client scopes (Keycloak local đã thêm).

Ví dụ:
  python get_tokens.py student lecturer student_b lecturer_b
  python get_tokens.py --issuer http://localhost:8180/realms/ptit-wgs student
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import os
import secrets
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ROLES = ("student", "student_b", "lecturer", "lecturer_b")
CALLBACK_PORT = 5174
REDIRECT_URI = f"http://localhost:{CALLBACK_PORT}/eval-callback"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _claims(token: str) -> dict:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def _wait_for_code(expected_state: str, timeout: float) -> str:
    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if query.get("state", [""])[0] != expected_state:
                self.send_response(400); self.end_headers(); self.wfile.write(b"state khong khop")
                return
            if "error" in query:
                result["error"] = query["error"][0] + ": " + query.get("error_description", [""])[0]
            else:
                result["code"] = query.get("code", [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h3>Đã nhận mã đăng nhập. Đóng tab này và quay lại terminal.</h3>".encode())

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", CALLBACK_PORT), Handler)
    server.timeout = 1
    thread = threading.Thread(target=lambda: [server.handle_request() for _ in range(int(timeout))
                                              if not result], daemon=True)
    thread.start()
    thread.join(timeout)
    server.server_close()
    if "error" in result:
        raise SystemExit(f"Keycloak trả lỗi: {result['error']}")
    if not result.get("code"):
        raise SystemExit("Hết thời gian chờ đăng nhập.")
    return result["code"]


def login(issuer: str, client_id: str, role: str, timeout: float) -> dict:
    verifier = _b64url(secrets.token_bytes(48))
    state = secrets.token_urlsafe(16)
    params = {
        "client_id": client_id, "response_type": "code", "scope": "openid offline_access",
        "redirect_uri": REDIRECT_URI, "state": state, "prompt": "login",
        "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256",
    }
    url = f"{issuer}/protocol/openid-connect/auth?{urllib.parse.urlencode(params)}"
    print(f"\n[{role}] Đăng nhập bằng tài khoản cho vai '{role}' trong trình duyệt.")
    print(f"  Nếu trình duyệt không tự mở, dán link này vào: {url}")
    webbrowser.open(url)
    code = _wait_for_code(state, timeout)

    body = urllib.parse.urlencode({
        "grant_type": "authorization_code", "client_id": client_id, "code": code,
        "redirect_uri": REDIRECT_URI, "code_verifier": verifier,
    }).encode()
    request = urllib.request.Request(f"{issuer}/protocol/openid-connect/token", data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            tokens = json.load(response)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        hint = ""
        if "Offline tokens not allowed" in detail:
            hint = ("\n  Tài khoản thiếu quyền offline_access: trên trang quản trị, Users → tài khoản này →"
                    " Role mapping → Assign role → default-roles-ptit-wgs.")
        raise SystemExit(f"[{role}] Keycloak từ chối đổi mã lấy token (HTTP {e.code}): {detail}{hint}")
    claims = _claims(tokens["access_token"])
    roles = [r for r in claims.get("realm_access", {}).get("roles", []) if r.startswith("ROLE_")]
    print(f"  OK: user={claims.get('preferred_username')} roles={roles}")
    refresh = tokens.get("refresh_token", "")
    if refresh and _claims(refresh).get("typ") != "Offline":
        print("  CẢNH BÁO: Keycloak không cấp token offline (client web-grading-fe thiếu scope offline_access)."
              " Đăng nhập vai tiếp theo sẽ làm token của vai này hết hiệu lực sau 5 phút.")
    expected = "ROLE_LECTURER" if role.startswith("lecturer") else "ROLE_STUDENT"
    if expected not in roles:
        print(f"  CẢNH BÁO: tài khoản này không có {expected}, kiểm tra lại có đăng nhập đúng người không.")
    return {"access_token": tokens["access_token"], "refresh_token": tokens.get("refresh_token", "")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("roles", nargs="+", choices=ROLES)
    parser.add_argument("--issuer", default="http://localhost:8180/realms/ptit-wgs")
    parser.add_argument("--client-id", default="web-grading-fe")
    parser.add_argument("--out", default=str(ROOT / "tokens.json"))
    parser.add_argument("--timeout", type=float, default=300, help="số giây chờ mỗi lần đăng nhập")
    args = parser.parse_args()

    out = Path(args.out)
    data = json.loads(out.read_text()) if out.exists() else {}
    for role in args.roles:
        data[role] = login(args.issuer.rstrip("/"), args.client_id, role, args.timeout)
        out.write_text(json.dumps(data, indent=2))
        os.chmod(out, 0o600)
    print(f"\nĐã ghi {out} (các vai: {', '.join(sorted(data))}).")


if __name__ == "__main__":
    sys.exit(main())

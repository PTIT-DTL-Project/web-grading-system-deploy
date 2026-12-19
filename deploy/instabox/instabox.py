#!/usr/bin/env python3
"""Run the Instabox CLI with an API key loaded from a local dotenv file.

The dotenv file is parsed as plain data; it is never sourced or evaluated.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys


DEFAULT_ENV_FILE = Path(__file__).resolve().parent / ".env.instabox"


def load_dotenv(path: Path) -> dict[str, str]:
    """Read simple KEY=VALUE dotenv lines without shell expansion."""
    values: dict[str, str] = {}
    try:
        if os.name == "posix" and path.stat().st_mode & 0o077:
            raise RuntimeError(f"dotenv file cần quyền riêng tư (chạy chmod 600): {path}")
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise RuntimeError(f"Không đọc được dotenv file: {path}") from error

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        name, separator, value = line.partition("=")
        if not separator:
            continue
        name = name.strip()
        if not name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[name] = value
    return values


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Chạy Instabox CLI bằng INSTABOX_API_KEY trong .env.instabox."
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help=f"dotenv file (mặc định: {DEFAULT_ENV_FILE})",
    )
    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="các đối số truyền cho lệnh instabox (ví dụ: ls, ssh TEN_VM)",
    )
    args = parser.parse_args()

    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("thiếu lệnh Instabox; ví dụ: ls hoặc ssh TEN_VM")

    env_file = args.env_file.expanduser()
    try:
        dotenv = load_dotenv(env_file)
    except RuntimeError as error:
        print(f"LỖI: {error}", file=sys.stderr)
        return 2

    api_key = dotenv.get("INSTABOX_API_KEY", "").strip()
    if not api_key or api_key == "ibk_REPLACE_WITH_YOUR_KEY":
        print(
            f"LỖI: hãy điền INSTABOX_API_KEY trong {env_file}; không gửi key qua chat.",
            file=sys.stderr,
        )
        return 2

    child_env = os.environ.copy()
    # Prefer this file's key over any CLI session or inherited key.
    child_env["INSTABOX_API_KEY"] = api_key
    try:
        os.execvpe("instabox", ["instabox", *command], child_env)
    except FileNotFoundError:
        print("LỖI: không tìm thấy lệnh instabox trong PATH.", file=sys.stderr)
        return 127
    except OSError as error:
        print(f"LỖI: không chạy được instabox CLI ({error.strerror}).", file=sys.stderr)
        return 126
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

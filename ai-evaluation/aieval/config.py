"""Đọc cấu hình từ .env và chặn chạy nhầm sang môi trường không phải staging."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
CONFIRM_PHRASE = "I_CONFIRM_STAGING_TESTS"
RESET_PHRASE = "I_UNDERSTAND_DELETES_TEST_EXPLANATIONS"


def load_env(path: Path | None = None) -> dict[str, str]:
    """Đọc tệp KEY=VALUE đơn giản; biến môi trường của shell được ưu tiên."""
    env: dict[str, str] = {}
    path = path or ROOT / ".env"
    if path.exists():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            env[key.strip()] = value
    env.update({k: v for k, v in os.environ.items() if k in env or k.startswith(("AI_", "DEEPSEEK_", "JUDGE_"))})
    return env


@dataclass
class Config:
    base_url: str
    tokens_file: Path
    keycloak_client_id: str
    keycloak_token_url: str
    ai_db_url: str
    ai_db_write_url: str
    reset_confirmed: bool
    deepseek_api_key: str
    deepseek_base_url: str
    judge_model: str
    judge_backend: str
    run_timeout: float
    poll_interval: float
    pricing: dict

    @staticmethod
    def load(require_target: bool = True) -> "Config":
        env = load_env()
        base_url = env.get("BASE_URL", "").rstrip("/")
        if require_target:
            _guard_target(env, base_url)
        tokens = env.get("TOKENS_FILE", "tokens.json")
        return Config(
            base_url=base_url,
            tokens_file=(ROOT / tokens) if not Path(tokens).is_absolute() else Path(tokens),
            keycloak_client_id=env.get("KEYCLOAK_CLIENT_ID", "web-grading-fe"),
            keycloak_token_url=env.get("KEYCLOAK_TOKEN_URL", ""),
            ai_db_url=env.get("AI_DB_URL", ""),
            ai_db_write_url=env.get("AI_DB_WRITE_URL", ""),
            reset_confirmed=env.get("RESET_CONFIRM", "") == RESET_PHRASE,
            deepseek_api_key=env.get("DEEPSEEK_API_KEY", ""),
            deepseek_base_url=env.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/"),
            judge_model=env.get("JUDGE_MODEL", "deepseek-v4-pro"),
            judge_backend=env.get("JUDGE_BACKEND", "deepseek"),
            run_timeout=float(env.get("RUN_TIMEOUT_SECONDS", "180")),
            poll_interval=float(env.get("POLL_INTERVAL_SECONDS", "1.5")),
            pricing=json.loads((ROOT / "pricing.json").read_text(encoding="utf-8")),
        )


def _guard_target(env: dict[str, str], base_url: str) -> None:
    if env.get("TARGET_ENV") != "staging":
        raise SystemExit("TARGET_ENV phải là staging.")
    if env.get("RUN_CONFIRM") != CONFIRM_PHRASE:
        raise SystemExit(f"Điền RUN_CONFIRM={CONFIRM_PHRASE} trong .env sau khi đã kiểm tra đích chạy.")
    host = urlparse(base_url).hostname or ""
    expected = env.get("EXPECTED_STAGING_HOST", "")
    if not host or host != expected:
        raise SystemExit(f"Hostname của BASE_URL ({host!r}) không khớp EXPECTED_STAGING_HOST ({expected!r}).")
    if any(word in host for word in ("prod", "production")):
        raise SystemExit("Từ chối chạy trên host có dạng production.")

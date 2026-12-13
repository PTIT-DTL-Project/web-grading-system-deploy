"""Quy đổi token sang tiền theo bảng giá DeepSeek trong pricing.json (có giờ cao điểm)."""
from __future__ import annotations

from datetime import datetime, timezone


def resolve_model(pricing: dict, model: str | None) -> tuple[str, dict]:
    models = pricing["models"]
    if model:
        lowered = model.lower()
        for name, spec in models.items():
            names = [name] + spec.get("aliases", [])
            if any(lowered == n.lower() or lowered.startswith(n.lower()) for n in names):
                return name, spec
    name = next(iter(models))  # mặc định: mô hình đầu tiên (deepseek-flash)
    return name, models[name]


def is_peak(pricing: dict, at: datetime | None) -> bool:
    if at is None:
        return False
    at = at.astimezone(timezone.utc) if at.tzinfo else at.replace(tzinfo=timezone.utc)
    windows = pricing.get("peak_windows_utc", {})
    if at.weekday() not in windows.get("weekdays", []):
        return False
    return any(start <= at.hour < end for start, end in windows.get("hours", []))


def cost_usd(pricing: dict, model: str | None, prompt_tokens: int, completion_tokens: int,
             cache_hit_tokens: int = 0, at: datetime | None = None) -> dict:
    name, spec = resolve_model(pricing, model)
    peak = is_peak(pricing, at)
    rate = spec["peak" if peak else "off_peak"]
    hit = min(cache_hit_tokens or 0, prompt_tokens or 0)
    miss = (prompt_tokens or 0) - hit
    usd = (hit * rate["input_cache_hit"] + miss * rate["input_cache_miss"]
           + (completion_tokens or 0) * rate["output"]) / 1_000_000
    return {"model": name, "peak": peak, "usd": usd, "vnd": usd * pricing.get("usd_to_vnd", 0)}

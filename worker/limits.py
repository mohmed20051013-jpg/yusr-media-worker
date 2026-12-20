"""Caps and size arithmetic, kept separate so they can be unit tested."""
from __future__ import annotations

from datetime import datetime, timezone

MAX_SOURCE_SECONDS = 3600          # hard ceiling: one hour of source video
MVSEP_SECONDS = 600                # below this the bot keeps using MVSEP
TELEGRAM_LIMIT = 50 * 1024 * 1024  # bot upload ceiling
SAFE_PART_BYTES = 44 * 1024 * 1024 # one part must stay well under the ceiling
MAX_PARTS = 8


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def normalize_state(state: dict, date: str) -> dict:
    """Roll the usage counters over when the day changes."""
    if not isinstance(state, dict) or state.get("date") != date:
        return {"date": date, "total": 0, "users": {}}
    state.setdefault("users", {})
    state.setdefault("total", 0)
    return state


def check_and_count(state: dict, chat_id: int, *, global_cap: int,
                    per_user_cap: int) -> tuple[dict, str | None]:
    """Return the updated state and a refusal code, or None when allowed."""
    key = str(chat_id)
    used = int(state["users"].get(key, 0))
    if used >= per_user_cap:
        return state, "user_cap"
    if int(state["total"]) >= global_cap:
        return state, "global_cap"
    state["users"][key] = used + 1
    state["total"] = int(state["total"]) + 1
    return state, None


def part_plan(size_bytes: int, duration_seconds: float) -> dict:
    """How to deliver a finished file.

    Returns {"mode": "single"} or {"mode": "parts", "parts": n, "segment": s}.
    """
    if size_bytes <= TELEGRAM_LIMIT:
        return {"mode": "single"}
    bitrate = max(size_bytes * 8.0 / max(duration_seconds, 1.0), 1.0)
    segment = int(SAFE_PART_BYTES * 8 / bitrate * 0.85)
    segment = max(segment, 60)
    parts = int(duration_seconds // segment) + 1
    if parts > MAX_PARTS:
        return {"mode": "too_big", "parts": parts}
    return {"mode": "parts", "parts": parts, "segment": segment}

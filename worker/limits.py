"""Caps and size arithmetic, kept separate so they can be unit tested."""
from __future__ import annotations

from datetime import datetime, timezone

MAX_SOURCE_SECONDS = 3600          # hard ceiling: one hour of source video
MVSEP_SECONDS = 600                # below this the bot keeps using MVSEP
TELEGRAM_LIMIT = 50 * 1024 * 1024  # bot upload ceiling
SAFE_PART_BYTES = 44 * 1024 * 1024 # one part must stay well under the ceiling
MAX_PARTS = 8

RUN_PREFIX = "media-"


def run_name(chat_id: int | str) -> str:
    """The run title that lets a run be counted against its user."""
    return f"{RUN_PREFIX}{chat_id}"


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")


def decide(total_runs: int, user_runs: int, *, global_cap: int,
           per_user_cap: int) -> str | None:
    """Refusal code for this request, or None when it may run.

    Both counts include the run asking the question.
    """
    if user_runs > per_user_cap:
        return "user_cap"
    if total_runs > global_cap:
        return "global_cap"
    return None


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

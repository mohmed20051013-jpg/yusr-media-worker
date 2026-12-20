"""Caps and size arithmetic, kept separate so they can be unit tested."""
from __future__ import annotations

import math
from datetime import datetime, timezone

# Measured on real runs: 0.35-0.46 s of processing per second of audio (Demucs htdemucs,
# 4-core runner, -j 2). 20 minutes of source is 7-9 minutes of runner time.
# The bot's own video gate stops at 20 minutes, so the two never disagree.
MAX_SOURCE_SECONDS = 1200
MVSEP_SECONDS = 600                # below this the bot keeps using MVSEP
TELEGRAM_LIMIT = 50 * 1024 * 1024  # bot upload ceiling
SAFE_PART_BYTES = 44 * 1024 * 1024 # one part must stay well under the ceiling
MAX_PARTS = 12


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")


def global_ok(total_runs: int, cap: int) -> bool:
    """Is today's allowance left? `total_runs` includes the run asking."""
    return total_runs <= cap


def part_plan(size_bytes: int, duration_seconds: float) -> dict:
    """How to deliver a finished file.

    Returns {"mode": "single"} or {"mode": "parts", "parts": n, "segment": s}.
    """
    if size_bytes <= TELEGRAM_LIMIT:
        return {"mode": "single"}
    bitrate = max(size_bytes * 8.0 / max(duration_seconds, 1.0), 1.0)
    segment = int(SAFE_PART_BYTES * 8 / bitrate * 0.85)
    # Never make more parts than a person would tolerate: a shorter segment
    # keeps every part under the ceiling anyway.
    segment = max(segment, int(math.ceil(duration_seconds / MAX_PARTS)), 60)
    parts = int(duration_seconds // segment) + 1
    if parts > MAX_PARTS:
        return {"mode": "too_big", "parts": parts}
    return {"mode": "parts", "parts": parts, "segment": segment}

"""Bridge from the Yusr bot to the GitHub Actions media worker.

This file is a drop-in for the yusr-bot repo. Nothing else in the bot changes:
the bot keeps MVSEP for everything it handles today, and hands only the long
videos to the worker.

Wiring (3 lines in the bot):

    from yusr_actions import route, dispatch, MSG_TOO_LONG, MSG_DISPATCHED

    decision = route(duration_seconds)          # "mvsep" | "actions" | "too_long"
    if decision == "too_long":
        await message.answer(MSG_TOO_LONG)
    elif decision == "actions":
        await dispatch(media_url, chat_id=message.chat.id)
        await message.answer(MSG_DISPATCHED)
    else:
        ...existing MVSEP path...

The worker sends every later message itself (start, failure, the file), so the
bot does not need to poll: the user hears from @YusrMax_bot either way.

Needs one env var on the bot: GITHUB_DISPATCH_TOKEN, a fine-grained token with
"Actions: read and write" on the yusr-media-worker repo only.
"""
from __future__ import annotations

import os

import aiohttp

OWNER = "mohmed20051013-jpg"
REPO = "yusr-media-worker"
WORKFLOW = "separate.yml"
REF = "main"

MVSEP_LIMIT = 600    # seconds; MVSEP free tier stops at 10 minutes
HARD_LIMIT = 3600    # seconds; the worker refuses anything longer

MSG_TOO_LONG = ("😕 الفيديو أطول من ساعة. أقصى مدة لإزالة الموسيقى ساعة واحدة — "
                "ابعت فيديو أقصر.")
MSG_DISPATCHED = ("🎧 الفيديو طويل، فبعتّه لماكينة أقوى تشيل الموسيقى. "
                  "هياخد وقت — هبعتلك الملف هنا أول ما يخلص.")
MSG_QUEUE_FAILED = "😕 مش قادر أبدأ المعالجة دلوقتي. ابعت الرابط تاني بعد شوية."


def route(duration_seconds: float | None) -> str:
    """Which path a music-removal request takes."""
    if duration_seconds is None:
        return "mvsep"          # unknown length: keep the existing behaviour
    if duration_seconds > HARD_LIMIT:
        return "too_long"
    if duration_seconds > MVSEP_LIMIT:
        return "actions"
    return "mvsep"


async def dispatch(url: str, chat_id: int, request_id: str = "") -> bool:
    """Ask the worker to process this link. Returns False when GitHub refused."""
    token = os.environ.get("GITHUB_DISPATCH_TOKEN", "").strip()
    if not token:
        return False
    endpoint = (f"https://api.github.com/repos/{OWNER}/{REPO}"
                f"/actions/workflows/{WORKFLOW}/dispatches")
    payload = {"ref": REF,
               "inputs": {"url": url, "chat_id": str(chat_id), "request_id": request_id}}
    headers = {"Authorization": f"Bearer {token}",
               "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(endpoint, json=payload, headers=headers,
                                    timeout=aiohttp.ClientTimeout(total=30)) as resp:
                return resp.status == 204
    except aiohttp.ClientError:
        return False

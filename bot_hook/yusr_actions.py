"""Bridge from the Yusr bot to the GitHub Actions media worker.

This file is a drop-in for the yusr-bot repo. The bot keeps MVSEP for everything it handles
today and hands only the long videos to the worker.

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

The worker sends every later message itself (start, failure, the file), so the bot does not
need to poll: the user hears from @YusrMax_bot either way.

Needs one env var on the bot: GITHUB_DISPATCH_TOKEN, a fine-grained token with
"Actions: read and write" on the yusr-media-worker repo only.

Privacy: the repository is public, so everything the dispatch carries is public too - the run
list, the inputs and the logs. Nothing readable ever travels: the link and the chat id are
sealed with a key both sides already hold (the bot token), exactly as worker/request.py opens
them, and the only input is that sealed box.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os

import aiohttp
from nacl.secret import SecretBox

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


def _key() -> bytes:
    """The same derivation worker/request.py uses: the bot token both sides already hold."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("no key material: TELEGRAM_BOT_TOKEN is empty")
    return hashlib.sha256(token.encode()).digest()


def seal(url: str, chat_id: int, request_id: str = "") -> str:
    """The one value a dispatch carries: the link and the chat, sealed."""
    payload = {"url": url, "chat_id": int(chat_id), "request_id": request_id}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.b64encode(SecretBox(_key()).encrypt(raw)).decode()


async def dispatch(url: str, chat_id: int, request_id: str = "") -> bool:
    """Ask the worker to process this link. Returns False when GitHub refused.

    The inputs carry the sealed box and nothing else: no link, no chat id, no request id.
    """
    token = os.environ.get("GITHUB_DISPATCH_TOKEN", "").strip()
    if not token:
        return False
    try:
        sealed = seal(url, chat_id, request_id)
    except RuntimeError:
        return False
    endpoint = (f"https://api.github.com/repos/{OWNER}/{REPO}"
                f"/actions/workflows/{WORKFLOW}/dispatches")
    payload = {"ref": REF, "inputs": {"req": sealed}}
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

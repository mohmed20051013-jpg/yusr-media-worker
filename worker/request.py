"""Open the encrypted request the bot dispatches.

The workflow's inputs are visible in a public repository's run, so the bot never sends
the media link or the Telegram chat id in the clear: it sends one sealed box, and the key
lives only in this repository's Actions secrets and on the bot's host.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os

from nacl.secret import SecretBox


def _key() -> bytes:
    """The shared key is derived from the bot token, which both sides already hold.

    Keeping a second secret in step with the bot's own turned out to be the fragile
    part: the two sides drifted apart and every request failed to open. One value,
    held in two places that already exist, cannot drift.
    """
    explicit = os.environ.get("ACTIONS_REQUEST_KEY", "").strip()
    if explicit:
        raw = base64.b64decode(explicit)
        if len(raw) == SecretBox.KEY_SIZE:
            return raw
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("no key material: TELEGRAM_BOT_TOKEN is empty")
    return hashlib.sha256(token.encode()).digest()


def decrypt(blob: str) -> dict:
    key = _key()
    raw = SecretBox(key).decrypt(base64.b64decode(blob.strip()))
    payload = json.loads(raw)
    if not isinstance(payload, dict) or "url" not in payload or "chat_id" not in payload:
        raise RuntimeError("request payload is incomplete")
    return {"url": str(payload["url"]), "chat_id": int(payload["chat_id"]),
            "request_id": str(payload.get("request_id", ""))}

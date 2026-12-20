"""Open the encrypted request the bot dispatches.

The workflow's inputs are visible in a public repository's run, so the bot never sends
the media link or the Telegram chat id in the clear: it sends one sealed box, and the key
lives only in this repository's Actions secrets and on the bot's host.
"""
from __future__ import annotations

import base64
import json
import os

from nacl.secret import SecretBox


def decrypt(blob: str) -> dict:
    key = base64.b64decode(os.environ.get("ACTIONS_REQUEST_KEY", "").strip())
    if len(key) != SecretBox.KEY_SIZE:
        raise RuntimeError("ACTIONS_REQUEST_KEY is missing or the wrong length")
    raw = SecretBox(key).decrypt(base64.b64decode(blob.strip()))
    payload = json.loads(raw)
    if not isinstance(payload, dict) or "url" not in payload or "chat_id" not in payload:
        raise RuntimeError("request payload is incomplete")
    return {"url": str(payload["url"]), "chat_id": int(payload["chat_id"]),
            "request_id": str(payload.get("request_id", ""))}

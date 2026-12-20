"""Minimal Telegram Bot API helpers used by the media worker."""
from __future__ import annotations

import os
import time

import requests

API = "https://api.telegram.org/bot{token}/{method}"


def _token() -> str:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    return token


def call(method: str, *, data: dict | None = None, files: dict | None = None,
         timeout: int = 300, attempts: int = 3) -> dict:
    """Call one Bot API method, retrying on network errors and 5xx."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            r = requests.post(API.format(token=_token(), method=method),
                              data=data or {}, files=files, timeout=timeout)
            body = r.json() if r.content else {}
            if r.status_code == 200 and body.get("ok"):
                return body
            last = f"HTTP {r.status_code}: {body.get('description', r.text[:200])}"
            # 429 means wait, not retry blindly
            wait = (body.get("parameters") or {}).get("retry_after")
            if r.status_code == 429 and wait:
                time.sleep(min(int(wait), 60))
                continue
            if r.status_code < 500:
                break
        except requests.RequestException as exc:  # network hiccup
            last = f"{type(exc).__name__}: {exc}"
        time.sleep(2 * attempt)
    raise RuntimeError(f"Telegram {method} failed: {last}")


def send_message(chat_id: int, text: str, *, reply_to: int | None = None) -> dict:
    data = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if reply_to:
        data["reply_to_message_id"] = reply_to
    return call("sendMessage", data=data, timeout=60)


def send_video(chat_id: int, path: str, caption: str, *, duration: int | None = None) -> dict:
    with open(path, "rb") as fh:
        files = {"video": (os.path.basename(path), fh, "video/mp4")}
        data = {"chat_id": chat_id, "caption": caption, "supports_streaming": True}
        if duration:
            data["duration"] = duration
        return call("sendVideo", data=data, files=files, timeout=1800)


def send_document(chat_id: int, path: str, caption: str) -> dict:
    with open(path, "rb") as fh:
        files = {"document": (os.path.basename(path), fh, "application/octet-stream")}
        return call("sendDocument", data={"chat_id": chat_id, "caption": caption},
                    files=files, timeout=1800)

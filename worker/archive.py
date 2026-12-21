"""Keep every finished file in the Yusr archive group, and reuse what is already there.

Same rules as the bot's local engine:
  - one entry per link and variant, keyed exactly like the bot keys it (normalised link plus
    the variant word), so a repeat finds it whether the bot or the worker stored it;
  - the caption carries the source link and the variant marker (#yusr:video:nomusic), which is
    what makes an entry recognisable later;
  - a hit is copied to the person's chat with copyMessage: no second download, no second upload.

The index lives in the bot's own database (bridge_files), the same table the bot writes. The
worker only ever adds a row after the message is really in the group.
"""
from __future__ import annotations

import os
import urllib.parse
from datetime import datetime, timezone

import telegram

ARCHIVE_CHAT = os.environ.get("ARCHIVE_CHAT_ID", "").strip()
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

# A parameter whose value is a permission, not an address: whoever holds it is allowed in,
# and it stops working when it expires. Any of these means the link belongs to one person.
SIGNATURE_PARAMS = {
    "signature", "sig", "token", "expiry", "expires", "exp", "e", "oe", "key", "apikey",
    "api_key", "auth", "authorization", "access_token", "credential", "hmac", "hash",
    "secret", "session", "policy", "key-pair-id", "st", "se", "sp", "sv", "skoid",
    "x-amz-signature", "x-amz-credential", "x-amz-security-token", "x-amz-date",
    "x-goog-signature", "x-goog-credential", "x-goog-date", "x-goog-expires",
    "googleaccessid",
}
# A host whose sharing cannot be shown public from the link alone.
UNVERIFIABLE_HOSTS = ("drive.google.com", "docs.google.com", "drive.usercontent.google.com")
PRIVATE_PATHS = ("/private/",)
PRIVATE_TELEGRAM = ("t.me/c/", "t.me/+")

_SAID = set()


def log(msg: str) -> None:
    """The worker's own log shape. Imported lazily so this module stays importable alone."""
    print(msg, flush=True)


def private_reason(url):
    """Why this link must never be archived, or None when it may be.

    The archive posts the link in the caption and serves the same file to anyone who asks
    for it, so a link that belongs to one person must never get in.
    """
    raw = (url or "").strip()
    if not raw:
        return "empty"
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() != "https":
        return "not https"
    host = (parsed.hostname or "").lower()
    if not host:
        return "no host"
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith((".local", ".internal", ".lan")):
        return "local host"
    if host.startswith(("10.", "192.168.", "169.254.")):
        return "private address"
    if host.startswith("172."):
        try:
            if 16 <= int(host.split(".")[1]) <= 31:
                return "private address"
        except (IndexError, ValueError):
            pass
    if host in UNVERIFIABLE_HOSTS or host.endswith(".drive.google.com"):
        return "drive sharing cannot be checked from the link"
    if any(p in parsed.path for p in PRIVATE_PATHS):
        return "private path"
    if any(p in raw for p in PRIVATE_TELEGRAM):
        return "private telegram link"
    names = {k.lower() for k, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)}
    names |= {k.lower() for k, _ in urllib.parse.parse_qsl(parsed.fragment, keep_blank_values=True)}
    if names & SIGNATURE_PARAMS:
        return "signed or expiring link"
    return None


def is_private(url) -> bool:
    return private_reason(url) is not None


def allowed(url) -> bool:
    """True when this link may be archived. Says the decision once per link, never the link."""
    if not is_private(url):
        return True
    if url not in _SAID:
        _SAID.add(url)
        if len(_SAID) > 500:
            _SAID.clear()
        log("archive: skipped-private")
    return False

_TRACKING = ("si", "t", "feature", "utm_source", "utm_medium", "utm_campaign", "utm_term",
             "utm_content", "fbclid", "gclid", "igshid", "igsh", "pp", "ref", "ref_src", "s",
             "is_from_webapp")


def normalise(url: str) -> str:
    """The bot's own rule, copied: the same clip from two apps must land on one key."""
    try:
        parts = urllib.parse.urlparse(url)
    except ValueError:
        return url
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() not in _TRACKING]
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host == "youtu.be" or host.endswith("youtube.com"):
        vid = None
        if host == "youtu.be":
            vid = parts.path.strip("/").split("/")[0] or None
        elif parts.path.startswith("/shorts/"):
            seg = parts.path.split("/")
            vid = seg[2] if len(seg) > 2 else None
        else:
            vid = dict(query).get("v")
        if vid:
            return "youtube:" + vid
        query = [(k, v) for k, v in query if k != "v"]
    path = parts.path.rstrip("/") or "/"
    tail = "&".join("{0}={1}".format(k, v) for k, v in sorted(query))
    return host + path + (("?" + tail) if tail else "")


def key(url: str, variant: str) -> str:
    return "{0}|{1}".format(normalise(url), variant)


def caption(url: str, variant: str) -> str:
    return "{0} #yusr:{1}".format(url, variant)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def lookup(key_value: str):
    """(chat_id, message_id) when the archive already holds this link and variant."""
    if not DATABASE_URL:
        return None
    import asyncio
    import asyncpg

    async def run():
        conn = await asyncpg.connect(DATABASE_URL, statement_cache_size=0, timeout=20)
        try:
            row = await conn.fetchrow(
                "SELECT chat_id, message_id FROM bridge_files WHERE key=$1", key_value)
            return (int(row["chat_id"]), int(row["message_id"])) if row else None
        finally:
            await conn.close()

    return asyncio.run(run())


def remember(key_value: str, chat_id: int, message_id: int, kind: str) -> None:
    """Record the row the bot would have written, so its own lookup finds this entry too."""
    if not DATABASE_URL:
        return
    import asyncio
    import asyncpg

    async def run():
        conn = await asyncpg.connect(DATABASE_URL, statement_cache_size=0, timeout=20)
        try:
            await conn.execute(
                "INSERT INTO bridge_files(key, chat_id, message_id, kind, created_at) "
                "VALUES($1,$2,$3,$4,$5) ON CONFLICT (key) DO UPDATE SET "
                "chat_id=EXCLUDED.chat_id, message_id=EXCLUDED.message_id, kind=EXCLUDED.kind",
                key_value, int(chat_id), int(message_id), kind, _now())
        finally:
            await conn.close()

    asyncio.run(run())


def serve_from_archive(key_value: str, chat_id: int) -> bool:
    """Copy the stored file to the person instead of downloading it again."""
    hit = lookup(key_value)
    if not hit:
        return False
    archive_chat, message_id = hit
    telegram.call("copyMessage", data={"chat_id": chat_id, "from_chat_id": archive_chat,
                                       "message_id": message_id}, timeout=300)
    return True


def keep(url: str, path: str, variant: str = "video:nomusic", kind: str = "video",
         duration: int | None = None) -> int | None:
    """Post the finished file into the archive and index it. Returns the message id."""
    if not ARCHIVE_CHAT:
        return None
    key_value = key(url, variant)
    if lookup(key_value):
        return None                       # already there: nothing to add
    body = telegram.send_video(int(ARCHIVE_CHAT), path, caption(url, variant), duration=duration)
    message_id = int(((body.get("result") or {}).get("message_id")) or 0)
    if message_id:
        remember(key_value, int(ARCHIVE_CHAT), message_id, kind)
    return message_id or None

"""The dispatch carries a sealed box and nothing else.

This repository is public: the inputs of a dispatch are visible to anyone, so a test here is
worth more than a comment. The sealed box is opened with the worker's own decoder.
"""
import asyncio
import base64
import json
import os

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123456:TEST-TOKEN-for-unit-tests")

import worker.request as request_box  # noqa: E402
from bot_hook import yusr_actions  # noqa: E402


def test_the_sealed_box_opens_with_the_worker_key():
    sealed = yusr_actions.seal("https://example.invalid/v.mp4", 42, "req-1")
    payload = request_box.decrypt(sealed)
    assert payload == {"url": "https://example.invalid/v.mp4", "chat_id": 42, "request_id": "req-1"}


def test_the_box_is_not_readable_without_the_key():
    sealed = yusr_actions.seal("https://example.invalid/v.mp4", 42)
    raw = base64.b64decode(sealed)
    assert b"example.invalid" not in raw
    assert b"42" not in raw[:8]


def test_the_dispatch_sends_only_the_sealed_request(monkeypatch):
    sent = {}

    class FakeResponse:
        status = 204

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    class FakeSession:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def post(self, endpoint, json=None, headers=None, timeout=None):
            sent["endpoint"] = endpoint
            sent["json"] = json
            return FakeResponse()

    monkeypatch.setattr(yusr_actions.aiohttp, "ClientSession", FakeSession)
    monkeypatch.setenv("GITHUB_DISPATCH_TOKEN", "test-token")

    ok = asyncio.run(yusr_actions.dispatch("https://example.invalid/v.mp4", 42, "req-1"))
    assert ok is True
    assert set(sent["json"]["inputs"]) == {"req"}, "nothing but the sealed box may travel"
    body = json.dumps(sent["json"])
    assert "example.invalid" not in body and "42" not in body.replace("2022-11-28", "")
    assert request_box.decrypt(sent["json"]["inputs"]["req"])["chat_id"] == 42


def test_without_a_dispatch_token_it_refuses(monkeypatch):
    monkeypatch.delenv("GITHUB_DISPATCH_TOKEN", raising=False)
    assert asyncio.run(yusr_actions.dispatch("https://example.invalid/v.mp4", 42)) is False

"""Archive keys, captions, and reuse, without a database or a network."""
import os

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123456:TEST-TOKEN")

from worker import archive  # noqa: E402


def test_the_key_is_the_bot_key():
    assert archive.normalise("https://www.YouTube.com/watch?v=abc&t=30") == "youtube:abc"
    assert archive.normalise("https://youtu.be/abc?si=xyz") == "youtube:abc"
    assert archive.normalise("https://www.instagram.com/reel/XYZ/?igsh=1") == "instagram.com/reel/XYZ"
    assert archive.key("https://youtu.be/abc", "video:nomusic") == "youtube:abc|video:nomusic"


def test_the_caption_carries_the_link_and_the_variant():
    assert archive.caption("https://youtu.be/abc", "video:nomusic") == "https://youtu.be/abc #yusr:video:nomusic"


def test_a_hit_is_copied_instead_of_downloaded(monkeypatch):
    copied = {}

    def fake_lookup(key):
        return (-100, 77)

    def fake_call(method, data=None, files=None, timeout=None):
        copied['method'] = method
        copied['data'] = data
        return {"ok": True, "result": {"message_id": 5}}

    monkeypatch.setattr(archive, "lookup", fake_lookup)
    monkeypatch.setattr(archive.telegram, "call", fake_call)
    assert archive.serve_from_archive("youtube:abc|video:nomusic", 42) is True
    assert copied['method'] == "copyMessage"
    assert copied['data'] == {"chat_id": 42, "from_chat_id": -100, "message_id": 77}


def test_a_miss_downloads_normally(monkeypatch):
    monkeypatch.setattr(archive, "lookup", lambda key: None)
    assert archive.serve_from_archive("k", 42) is False


def test_keep_posts_and_indexes(monkeypatch, tmp_path):
    stored = {}
    monkeypatch.setattr(archive, "ARCHIVE_CHAT", "-100")
    monkeypatch.setattr(archive, "lookup", lambda key: None)
    monkeypatch.setattr(archive, "remember", lambda k, c, m, kind: stored.update(key=k, chat=c, msg=m, kind=kind))

    def fake_send(chat_id, path, caption, duration=None):
        return {"ok": True, "result": {"message_id": 555}}

    monkeypatch.setattr(archive.telegram, "send_video", fake_send)
    f = tmp_path / "v.mp4"
    f.write_bytes(b"x")
    assert archive.keep("https://youtu.be/abc", str(f)) == 555
    assert stored == {"key": "youtube:abc|video:nomusic", "chat": -100, "msg": 555, "kind": "video"}


def test_keep_does_nothing_when_it_is_already_stored(monkeypatch, tmp_path):
    monkeypatch.setattr(archive, "ARCHIVE_CHAT", "-100")
    monkeypatch.setattr(archive, "lookup", lambda key: (-100, 9))

    def boom(*a, **kw):
        raise AssertionError("a second upload must not happen")

    monkeypatch.setattr(archive.telegram, "send_video", boom)
    f = tmp_path / "v.mp4"
    f.write_bytes(b"x")
    assert archive.keep("https://youtu.be/abc", str(f)) is None

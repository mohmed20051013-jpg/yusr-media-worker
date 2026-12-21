"""A link that belongs to one person never enters the shared archive."""
import archive


def test_a_public_link_may_be_archived():
    for url in ("https://download.samplelib.com/mp4/sample-10s.mp4",
                "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
                "https://youtu.be/aqz-KE-bpKQ?t=30"):
        assert archive.allowed(url) is True, url
        assert archive.private_reason(url) is None, url


def test_a_signed_or_expiring_link_never_enters():
    for url in ("https://drive.google.com/uc?id=abc&token=SECRET",
                "https://s3.amazonaws.com/b/c.mp4?X-Amz-Signature=d&X-Amz-Credential=A",
                "https://cdn.example.com/v.mp4?signature=abc",
                "https://cdn.example.com/v.mp4?expires=1797800000&sig=x",
                "https://fbcdn.example.com/v.mp4?e=1797800000&oe=17978FFFF",
                "https://cdn.example.com/v.mp4?key=abc",
                "https://cdn.example.com/v.mp4?auth=abc",
                "https://storage.googleapis.com/b/v.mp4?X-Goog-Signature=abc",
                "https://cdn.example.com/v.mp4?Policy=abc&Key-Pair-Id=K1"):
        assert archive.is_private(url) is True, url
        assert archive.allowed(url) is False, url


def test_private_paths_channels_and_unverifiable_sharing_are_out():
    assert archive.is_private("https://drive.google.com/file/d/1abc/view")
    assert archive.is_private("https://docs.google.com/document/d/1abc/edit")
    assert archive.is_private("https://example.com/private/clip.mp4")
    assert archive.is_private("https://t.me/c/1234567890/45")
    assert archive.is_private("https://t.me/+AbCdEfGh")


def test_nothing_but_public_https():
    assert archive.is_private("http://download.samplelib.com/mp4/sample-10s.mp4")
    assert archive.is_private("file:///tmp/clip.mp4")
    assert archive.is_private("http://localhost:8080/clip.mp4")
    assert archive.is_private("http://192.168.1.5/clip.mp4")
    assert archive.is_private("http://10.0.0.2/clip.mp4")
    assert archive.is_private("")
    assert archive.is_private("not a url")


def test_the_log_says_the_decision_and_never_the_link(capsys):
    archive._SAID.clear()
    url = "https://drive.google.com/file/d/1SECRETID/view"
    assert archive.allowed(url) is False
    assert archive.allowed(url) is False
    out = capsys.readouterr().out
    assert out.count("archive: skipped-private") == 1
    assert "SECRETID" not in out

#!/usr/bin/env python3
"""Remove the music from a video and keep the voice, then deliver it.

Run by .github/workflows/separate.yml, on demand, one video per run:

    python worker/separate.py --url URL --chat-id ID --request-id ID

Every user-visible message is sent through the Yusr bot so the person who
asked for the video gets it in the same Telegram chat.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import archive  # noqa: E402
import limits  # noqa: E402
import request as request_box  # noqa: E402
import telegram  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "yusr-work")
T0 = time.time()
ARCHIVE_VARIANT = "video:nomusic"   # the bot's own word for a video with the music removed
STAGES: list[tuple[str, float]] = []


def log(msg: str) -> None:
    print(f"[{time.time() - T0:7.1f}s] {msg}", flush=True)


def mask(value) -> None:
    """Ask the runner to hide this value from everything printed after now."""
    print(f"::add-mask::{value}", flush=True)


def stage(name: str, since: float) -> None:
    STAGES.append((name, time.time() - since))


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    # Only the program name: an argument can be the media link, and this log is public.
    name = os.path.basename(cmd[0])
    log("$ " + name)
    try:
        return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)
    except subprocess.CalledProcessError as exc:
        # The last lines of a failure explain it; keep them, with any link masked.
        tail = (exc.stderr or exc.stdout or "").strip().splitlines()[-12:]
        for line in tail:
            log(f"  {name}: {line[:300]}")
        raise


# --------------------------------------------------------------------------- #
# messages (Egyptian Arabic, same voice as the bot)
# --------------------------------------------------------------------------- #
MSG_START = ("🎧 استلمت الفيديو. إزالة الموسيقى بتحصل على ماكينة أقوى "
             "والملف طويل، فهياخد وقت. هبعتلك الملف هنا أول ما يخلص.")
MSG_TOO_LONG = ("😕 الفيديو أطول من ساعة. أقصى مدة لإزالة الموسيقى ساعة واحدة — "
                "ابعت فيديو أقصر.")
MSG_GLOBAL_CAP = ("⏳ الخدمة وصلت لحد طلبات النهاردة. جرّب تاني بكرة إن شاء الله.")
MSG_DOWNLOAD_FAIL = "😕 تعذر التنزيل. ابعت الرابط تاني."
MSG_PROCESS_FAIL = ("😕 حصلت مشكلة وأنا بشيل الموسيقى من الفيديو. "
                    "ابعت الرابط تاني بعد شوية.")
MSG_TOO_BIG = ("😕 الفيديو طلع أكبر من إن تيليجرام يستقبله. "
               "جرّب فيديو أقصر أو جودة أقل.")


def notify(chat_id: int, text: str) -> None:
    """Tell the user something, and leave a marker so the workflow's backstop
    step does not send a second message for the same failure."""
    try:
        telegram.send_message(chat_id, text)
        marker = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "notified")
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write("1")
    except Exception as exc:  # never mask the real error
        log(f"WARN could not send message: {exc}")


# --------------------------------------------------------------------------- #
# guards
# --------------------------------------------------------------------------- #
BLOCKED_HOSTS = re.compile(r"^(localhost|127\.|0\.0\.0\.0|10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)", re.I)


def guard_url(url: str) -> str:
    """Only plain public http(s) links; refuse anything pointing inside a network."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("unsupported url")
    host = parsed.hostname
    if BLOCKED_HOSTS.match(host):
        raise ValueError("private host")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("private ip")
    except ValueError as exc:
        if str(exc) == "private ip":
            raise
    return url.strip()


# --------------------------------------------------------------------------- #
# caps (counted from this workflow's own runs; no identity is stored anywhere)
# --------------------------------------------------------------------------- #
def over_global_cap() -> bool:
    """True when today's media runs have already used the whole allowance."""
    cap = int(os.environ.get("GLOBAL_DAILY_CAP", "8"))
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not token or not repo:
        log("WARN no GITHUB_TOKEN/GITHUB_REPOSITORY, running the cap check unchecked")
        return False
    try:
        resp = requests.get(
            f"https://api.github.com/repos/{repo}/actions/runs",
            params={"created": f">={limits.today_utc()}", "per_page": 100},
            headers={"Authorization": f"Bearer {token}",
                     "Accept": "application/vnd.github+json"},
            timeout=30)
        resp.raise_for_status()
        runs = resp.json().get("workflow_runs", [])
    except Exception as exc:
        log(f"WARN cap check failed ({exc}); letting this one through")
        return False
    media = [r for r in runs if r.get("path", "").endswith("separate.yml")]
    log(f"media runs today: {len(media)} (cap {cap})")
    return not limits.global_ok(len(media), cap)


# --------------------------------------------------------------------------- #
# media
# --------------------------------------------------------------------------- #
def cookies() -> list[str]:
    """YouTube wants a signed-in session; the bot's cookies arrive as a secret."""
    if os.environ.get("YT_NO_COOKIES", "").strip() == "1":
        return []
    raw = os.environ.get("YT_COOKIES", "").strip()
    if not raw:
        return []
    path = os.path.join(WORK, "cookies.txt")
    if not os.path.exists(path):
        import base64 as _b64
        data = _b64.b64decode(raw + "=" * (-len(raw) % 4))
        text = data.decode("utf-8", "replace")
        if text.count("\n") < 2:
            # A Netscape file that travelled through a single-line field has every
            # record glued together; yt-dlp then reads none of them.
            import re as _re
            fixed = _re.sub(r"\s(\.?[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+\t(?:TRUE|FALSE)\t/)",
                            lambda m: "\n" + m.group(1), text)
            text = "# Netscape HTTP Cookie File\n" + fixed.lstrip("\n") + "\n"
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        log(f"cookies loaded: {text.count(chr(10))} lines")
    return ["--cookies", path]


def probe(url: str) -> tuple[float | None, str]:
    """Duration in seconds (None when unknown) and a title.

    A plain --print is enough for the length and survives the clients that refuse
    the full -J dump, so it is tried first.
    """
    try:
        out = run(["yt-dlp", "--no-playlist", "--no-warnings", "--skip-download",
                   "--print", "%(duration)s", "--print", "%(title)s"]
                  + cookies() + [url]).stdout.splitlines()
        seconds = float(out[0]) if out and out[0] not in ("NA", "None", "") else None
        title = out[1] if len(out) > 1 else "video"
        if seconds:
            return seconds, title
    except (subprocess.CalledProcessError, ValueError) as exc:
        log(f"probe with --print failed: {type(exc).__name__}")
    try:
        out = run(["yt-dlp", "-J", "--no-playlist", "--no-warnings"] + cookies() + [url]).stdout
        info = json.loads(out)
        duration = info.get("duration")
        return (float(duration) if duration else None), info.get("title") or "video"
    except (subprocess.CalledProcessError, ValueError):
        log("probe could not read the length; it will be measured after download")
        return None, "video"


def ffprobe_duration(path: str) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", path]).stdout.strip()
    return float(out)


def download(url: str, max_seconds: float) -> str:
    target = os.path.join(WORK, "source.%(ext)s")
    height = "720" if max_seconds > 1200 else "1080"
    # Loose on purpose: YouTube serves odd codecs, and a strict selector that matches
    # nothing is a failed job for a video that is perfectly downloadable.
    fmt = f"bv*[height<={height}]+ba/b[height<={height}]/bv*+ba/best"
    extra = ["--extractor-args", os.environ.get("YT_EXTRACTOR_ARGS", "youtube:player_client=tv,web_safari")]
    run(["yt-dlp", "-f", fmt, "--merge-output-format", "mp4", "--no-playlist",
         "--no-warnings", "--newline"] + cookies() + extra + ["-o", target, url])
    for name in sorted(os.listdir(WORK)):
        if name.startswith("source."):
            return os.path.join(WORK, name)
    raise RuntimeError("download produced no file")


def separate(video: str, model: str = "htdemucs") -> tuple[str, float]:
    audio = os.path.join(WORK, "audio.wav")
    run(["ffmpeg", "-y", "-i", video, "-vn", "-ac", "2", "-ar", "44100", audio])
    out_dir = os.path.join(WORK, "sep")
    run(["python", "-m", "demucs", "--two-stems=vocals", "-n", model,
         "-j", os.environ.get("DEMUCS_JOBS", "2"), "-o", out_dir, audio])
    stem = os.path.join(out_dir, model, "audio", "vocals.wav")
    if not os.path.exists(stem):
        raise RuntimeError("demucs produced no vocals stem")
    return stem, os.path.getsize(audio)


def remux(video: str, vocals: str) -> str:
    out = os.path.join(WORK, "result.mp4")
    base = ["ffmpeg", "-y", "-i", video, "-i", vocals,
            "-map", "0:v:0", "-map", "1:a:0", "-shortest", "-movflags", "+faststart"]
    try:
        run(base + ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", out])
    except subprocess.CalledProcessError:
        log("stream copy failed, re-encoding video")
        run(base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                    "-c:a", "aac", "-b:a", "192k", out])
    return out


def split(result: str, segment: int) -> list[str]:
    parts_dir = os.path.join(WORK, "parts")
    os.makedirs(parts_dir, exist_ok=True)
    run(["ffmpeg", "-y", "-i", result, "-c", "copy", "-f", "segment",
         "-segment_time", str(segment), "-reset_timestamps", "1",
         os.path.join(parts_dir, "part_%03d.mp4")])
    parts = [os.path.join(parts_dir, n) for n in sorted(os.listdir(parts_dir))]
    if any(os.path.getsize(p) > limits.TELEGRAM_LIMIT for p in parts):
        log("a part is still too big, re-encoding the split")
        shutil.rmtree(parts_dir)
        os.makedirs(parts_dir, exist_ok=True)
        duration = ffprobe_duration(result)
        bitrate = int(limits.SAFE_PART_BYTES * 8 / max(segment, 1) * 0.9)
        run(["ffmpeg", "-y", "-i", result, "-c:v", "libx264", "-preset", "veryfast",
             "-b:v", f"{max(bitrate - 128000, 200000)}", "-c:a", "aac", "-b:a", "128k",
             "-f", "segment", "-segment_time", str(segment), "-reset_timestamps", "1",
             os.path.join(parts_dir, "part_%03d.mp4")])
        parts = [os.path.join(parts_dir, n) for n in sorted(os.listdir(parts_dir))]
    return parts


def deliver(chat_id: int, result: str) -> None:
    size = os.path.getsize(result)
    duration = int(ffprobe_duration(result))
    plan = limits.part_plan(size, duration)
    log(f"result {size / 1048576:.1f} MB, {duration}s -> {plan}")
    if plan["mode"] == "single":
        caption = f"✅ الفيديو من غير موسيقى — الصوت بس ({duration // 60}:{duration % 60:02d})"
        try:
            telegram.send_video(chat_id, result, caption, duration=duration)
        except Exception as exc:
            log(f"sendVideo failed ({exc}), sending as a document")
            telegram.send_document(chat_id, result, caption)
        return
    if plan["mode"] == "too_big":
        notify(chat_id, MSG_TOO_BIG)
        return
    parts = split(result, plan["segment"])
    total = len(parts)
    for index, part in enumerate(parts, start=1):
        telegram.send_document(chat_id, part,
                               f"✅ الجزء {index} من {total} — الفيديو من غير موسيقى")


# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", required=True,
                        help="sealed request from the bot: {url, chat_id, request_id}")
    parser.add_argument("--max-seconds", type=int, default=limits.MAX_SOURCE_SECONDS)
    parser.add_argument("--model", default=os.environ.get("DEMUCS_MODEL", "htdemucs"))
    args = parser.parse_args()

    try:
        payload = request_box.decrypt(args.request)
    except Exception as exc:
        log(f"ERROR cannot open the request: {type(exc).__name__}")
        return 1
    url, chat_id = payload["url"], payload["chat_id"]
    # From here on neither value may appear in this log, whatever fails.
    mask(url)
    mask(chat_id)
    # yt-dlp prints the media's own id, and for a direct link that id is the file name. Mask it
    # too, or the name travels into the public log through yt-dlp's own error lines.
    stem = urllib.parse.unquote(urllib.parse.urlparse(url).path.rsplit("/", 1)[-1].rsplit(".", 1)[0])
    if len(stem) >= 3:
        mask(stem)
    # The backstop step in the workflow needs the chat too, but must never print it.
    try:
        with open(os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "chat"), "w") as fh:
            fh.write(str(chat_id))
    except OSError:
        pass
    os.makedirs(WORK, exist_ok=True)
    log(f"request {payload['request_id'] or '-'} opened for chat {chat_id}")

    try:
        url = guard_url(url)
    except ValueError:
        notify(chat_id, MSG_DOWNLOAD_FAIL)
        return 2

    if over_global_cap():
        notify(chat_id, MSG_GLOBAL_CAP)
        return 0

    # A link that belongs to one person is delivered and never kept: it must not be served
    # to somebody else who happens to hold the same address.
    may_archive = archive.allowed(url)

    # Already in the archive under this link and variant? Copy it, do not download it again.
    if may_archive:
        try:
            if archive.serve_from_archive(archive.key(url, ARCHIVE_VARIANT), chat_id):
                log("served from the archive, nothing downloaded")
                return 0
        except Exception as exc:
            log(f"archive lookup skipped ({type(exc).__name__})")

    notify(chat_id, MSG_START)

    started = time.time()
    duration, _title = probe(url)
    stage("probe", started)
    if duration and duration > args.max_seconds:
        log(f"duration {duration:.0f}s over the cap")
        notify(chat_id, MSG_TOO_LONG)
        return 0

    started = time.time()
    try:
        video = download(url, duration or 0)
    except subprocess.CalledProcessError:
        notify(chat_id, MSG_DOWNLOAD_FAIL)
        return 3
    stage("download", started)

    if duration is None:
        duration = ffprobe_duration(video)
        if duration > args.max_seconds:
            notify(chat_id, MSG_TOO_LONG)
            return 0

    try:
        started = time.time()
        vocals, audio_bytes = separate(video, args.model)
        stage("separate", started)
        started = time.time()
        result = remux(video, vocals)
        stage("remux", started)
        started = time.time()
        deliver(chat_id, result)
        stage("deliver", started)
        # Keep a copy in the archive, with the same key and caption the bot uses. A failure here
        # never costs the person their file.
        if may_archive:
            try:
                message_id = archive.keep(url, result, variant=ARCHIVE_VARIANT, kind="video",
                                          duration=int(duration or 0) or None)
                log(f"archive: archived as message {message_id}" if message_id
                    else "archive: already there")
            except Exception as exc:
                log(f"archive store skipped ({type(exc).__name__})")
    except Exception as exc:
        log(f"ERROR {type(exc).__name__}: {exc}")
        notify(chat_id, MSG_PROCESS_FAIL)
        return 4

    log("timings: " + ", ".join(f"{n}={s:.0f}s" for n, s in STAGES) +
        f", total={time.time() - T0:.0f}s for {duration:.0f}s of video "
        f"({(time.time() - T0) / max(duration, 1):.2f}x realtime)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

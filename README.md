# yusr-media-worker

Media worker for the Yusr Telegram bot ([@YusrMax_bot](https://t.me/YusrMax_bot)).

The bot removes music from short videos through MVSEP, which stops at ten
minutes. This worker takes the longer ones: it downloads the video, separates
the voice from the music with [Demucs](https://github.com/adefossez/demucs),
puts the voice back on the original video track, and sends the result to the
chat that asked for it — through the same bot, so the person gets the file
where they started.

## How a request runs

1. The bot calls `workflow_dispatch` on `.github/workflows/separate.yml` with the
   media link and the Telegram `chat_id`.
2. The job reserves the day's slot in `state/usage.json`, then downloads the
   video with `yt-dlp`, extracts the audio, runs `demucs --two-stems=vocals`,
   and remuxes the vocals onto the video.
3. It sends the file with the bot token. Files over Telegram's 50 MB bot upload
   limit are split into parts of about 44 MB.
4. The runner is destroyed when the job ends. Nothing runs on a schedule.

## Limits

| Limit | Value | Where |
| --- | --- | --- |
| Longest source video | 60 minutes | `worker/limits.py` `MAX_SOURCE_SECONDS`, and the `max_seconds` input |
| Requests per user per day | 1 | `PER_USER_DAILY_CAP` (repo variable `MEDIA_PER_USER_DAILY_CAP`) |
| Requests per day, all users | 8 | `GLOBAL_DAILY_CAP` (repo variable `MEDIA_GLOBAL_DAILY_CAP`) |
| Short videos | under 10 minutes stay on MVSEP, 4 a day for VIP | the bot |

Over a cap, the user gets an Arabic message and the request is dropped; nothing
is queued for the next day. The user key is the Telegram `chat_id`.

## Failure handling

- Queue latency before the job starts: 30-60 seconds is normal.
- A job that fails after it started: the worker messages the user in Arabic
  (`MSG_PROCESS_FAIL`), and a backstop step in the workflow covers a crash
  before the Python process is up.
- A run killed mid-way: the job `timeout-minutes` (350) ends it and the failure
  step runs. If the runner itself dies, no message goes out.
- Two requests at once: the `concurrency` group runs them one after another.

## Secrets and variables

| Name | Kind | Purpose |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | secret | send the result and the status messages as the bot |
| `MEDIA_GLOBAL_DAILY_CAP` | variable (optional) | overrides the 8/day global cap |
| `MEDIA_PER_USER_DAILY_CAP` | variable (optional) | overrides 1/day per user |

## Local checks

```bash
pip install -r requirements-ci.txt
python -m pytest -q tests
```

`CI` runs those tests, byte-compiles the worker and does an ffmpeg smoke test on
every push.

## Measured on a real run

See the run linked in the repository's Actions tab; timings are printed at the
end of every job (`timings: probe=… download=… separate=… remux=… deliver=…`).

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

## Privacy

The repository is public, so its runs and logs are public too.

- The bot sends the media link and the Telegram chat id **encrypted** (a sealed box, key
  `ACTIONS_REQUEST_KEY`), never in the clear. The job opens it, immediately asks the
  runner to mask both values (`::add-mask::`), and writes the chat id to a temp file for
  the backstop step instead of printing it.
- The worker never prints a command line: an argument can be the media link.
- Nothing identifying goes into run names, step names or commit messages.
- **No media artifacts.** The finished file goes straight to Telegram; nothing is
  uploaded to the run, because on a public repository anyone could download it.

## Limits

| Limit | Value | Where |
| --- | --- | --- |
| Longest source video | 20 minutes, matching the bot's own video gate (measured: 7-9 min of runner time) | `worker/limits.py` `MAX_SOURCE_SECONDS`, and the `max_seconds` input |
| Requests per user per day | 1 | enforced by the bot, which is the only side that knows who is asking |
| Requests per day, all users | 8 | `GLOBAL_DAILY_CAP` (repo variable `MEDIA_GLOBAL_DAILY_CAP`), counted from the day's runs |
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
| `ACTIONS_REQUEST_KEY` | secret | opens the sealed request the bot dispatches |
| `MEDIA_GLOBAL_DAILY_CAP` | variable (optional) | overrides the 8/day global cap |
| `MEDIA_PER_USER_DAILY_CAP` | variable (optional) | overrides 1/day per user |

## Local checks

```bash
pip install -r requirements-ci.txt
python -m pytest -q tests
```

`CI` runs those tests, byte-compiles the worker and does an ffmpeg smoke test on
every push.

## Measured on a real run (2026-12-20)

10-minute source, 720p, Demucs `htdemucs` with `-j 2` on the standard runner:

| Stage | Seconds |
| --- | --- |
| probe | 2 |
| download | 1 |
| separate | 211 |
| remux | 10 |
| deliver (63.7 MB, split into 2 parts) | 10 |
| **processing total** | **235** |
| whole job, including image and pip install | 302 |

That is 0.39 s per second of audio, so 30 minutes of source is about 13 minutes of
runner time and a full hour would be about 25.

## Older notes

See the run linked in the repository's Actions tab; timings are printed at the
end of every job (`timings: probe=… download=… separate=… remux=… deliver=…`).

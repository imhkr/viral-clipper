# viral-clipper

Cut viral-worthy vertical clips from a YouTube video. Local CLI, Phase 1.

```
viral-clipper clip <youtube-url> [--clips 5] [--out out] [--work work]
viral-clipper auto [--limit 3] [--dry-run] [--only CarryMinati]
```

`auto` walks [`channels.txt`](channels.txt) — Hinglish/Hindi comedy, gaming, vlogs and
kids' game channels (CarryMinati, TriggeredInsaan, BB Ki Vines, Samay Raina, Zakir Khan,
Techno Gamerz, BabyBus, Kids Diana Show, Vlad and Niki, CoComelon, D Billions …) — takes each
channel's newest upload in range that hasn't been clipped yet, runs the full pipeline, and
records it in `work/seen.json` so it is never clipped twice. No YouTube API key needed.

Each channel line can carry a profile: `BabyBus kids`. The `kids` profile allows 1–45 minute
videos and scores with a toddler-attention rubric (bright motion, surprise, music, repetition)
instead of the adult hook/quotability rubric. Use `--profile kids` with `clip` or `--only`.

Output: `out/<video_id>/clip-NN-<title>.mp4` (1080×1920, burned captions) + `report.json`
with every clip's timestamps, rubric scores, hook line, and why it was chosen.

## How it decides what is viral

A three-stage funnel — nothing is a black box:

1. **Local shortlist (free).** `ffmpeg` measures loudness per second (EBU R128) and silence
   spans. Energy peaks expand to transcript sentence boundaries → up to 15 candidate windows
   of 20–60 s.
2. **Rubric scoring (≈$0.001/video).** Each window is scored independently by an LLM on
   hook / standalone / emotion / payoff / quotable / pacing. Top 8 survive, at least 90 s
   apart (adaptive for short videos).
3. **Vision confirmation (≈$0.007/video).** Six frames per finalist decide keep/drop, whether
   the visual matches the transcript, whether a 9:16 crop is safe, and **who is on screen**
   (named characters feed the title).
4. **Titles (≈$0.001/video).** A dedicated pass writes the display title from the channel name,
   transcript and vision subjects, so every title carries the creator **and** the character
   (e.g. `Throneful: Franklin & Michael Employee of the Month`).

Transcripts come from YouTube subtitles. The TokenHarbor Agent Pass has no audio-capable
model, so videos without subtitles are scored from audio energy + frames only and get **no
burned captions** (common for music-driven kids videos). The report flags this via
`transcript_estimated`.

## Setup

```sh
uv venv --python 3.12
uv pip install -e ".[dev]"
cp .env.example .env      # fill TOKENHARBOR_API_KEY
```

Requires `yt-dlp`, `ffmpeg`, `ffprobe` on PATH. This ffmpeg build does **not** need libass —
captions are rendered with Pillow and overlaid, so any ffmpeg works.

## Resumability

Every stage writes to `work/<video_id>/` and records a manifest. Re-running skips finished
stages (download, transcript, scoring, vision, render) unless inputs changed or `--refresh`.

| Flag | Effect |
|---|---|
| `--clips N` | clips to produce (default 5) |
| `--refresh` | re-run every stage |
| `--no-captions` | skip subtitles entirely |
| `--prune-source` | delete `source.mp4` after rendering |
| `--allow-long` | allow videos over 3 hours |

## Known limits

- Caption fonts: Devanagari uses the system font; Pillow here lacks libraqm, so conjuncts may
  shape imperfectly. Latin Hinglish is unaffected. Word-level karaoke captions are a later phase.
- No ASR on the Agent Pass: no subs means no captions, only energy/frame scoring.
- No word-level timing; cue timing is proportional within each transcript segment.
- Downloads are subject to YouTube's terms; clip only content you own or may reuse.

## Roadmap

- **Phase 2** — publish: YouTube Data API v3 upload, unlisted by default (quota: 1,600 units
  per upload, ~6/day at the default 10k quota). Blocked on your OAuth client.
- **Phase 3** — trending chart (`chart=mostPopular`) and a systemd timer on the VM. Channel
  discovery is already here (`auto`), no API key required.

## Tests

```sh
.venv/bin/python -m pytest -q
```

Integration tests build a synthetic video and mock the LLM, so they run offline.

## Deploy on a VM (optional, 24/7)

```sh
# from this Mac
rsync -az --exclude .venv --exclude work --exclude out --exclude ready \
  -e "ssh -i ~/.ssh/viral_clipper_nodaroo -p PORT" ./ root@HOST:/opt/viral-clipper/
ssh -i ~/.ssh/viral_clipper_nodaroo -p PORT root@HOST bash /opt/viral-clipper/deploy/setup-nodaroo.sh
```

Then edit `/opt/viral-clipper/.env` (TokenHarbor key, Telegram bot token + channel id),
`systemctl start viral-clipper.service`, and follow `journalctl -u viral-clipper -f`.
The timer runs `run --max-videos 3` every 3 hours; one job at a time, disk pruned by
`prune_ready` (newest 80 files).

## Telegram delivery

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (channel id like `-100...`, bot must be
channel admin). Each clip is posted with its title, description and hashtags; a summary
message follows. Without those variables the run stays local and prints the same summary.

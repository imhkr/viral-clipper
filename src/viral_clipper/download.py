"""yt-dlp wrapper: video + metadata + subtitles into work/<video_id>/."""
import re
from pathlib import Path
from typing import Optional

from .util import log, read_json, run

SUB_LANGS = "hi,hi-orig,hi-IN,en,en-orig"
SUB_PREFERENCE = ("hi", "hi-orig", "hi-IN", "en", "en-orig")

FRIENDLY_ERRORS = (
    ("Private video", "video is private"),
    ("Sign in to confirm your age", "video is age-restricted (needs cookies)"),
    ("not made this video available in your country", "video is geo-blocked"),
    ("Video unavailable", "video is unavailable or removed"),
    ("members-only", "video is members-only"),
)


def _friendly(exc: Exception) -> SystemExit:
    text = str(exc)
    for needle, message in FRIENDLY_ERRORS:
        if needle.lower() in text.lower():
            return SystemExit("download failed: %s" % message)
    return SystemExit("download failed:\n%s" % text)


def video_id_from_url(url: str) -> str:
    match = re.search(r"(?:v=|youtu\.be/|shorts/|live/)([\w-]{6,})", url)
    if not match:
        raise SystemExit("could not extract a YouTube video id from: %s" % url)
    return match.group(1)


def _attempt(url: str, vdir: Path, extra=None) -> None:
    cmd = [
        "yt-dlp", "--no-playlist", "--no-progress", "--retries", "3",
        "--ignore-errors",  # a failed subtitle track must not kill the run
        "--concurrent-fragments", "4",  # YouTube throttles per connection
        "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
        "--merge-output-format", "mp4",
        "--write-info-json", "--write-subs", "--write-auto-subs",
        "--sub-langs", SUB_LANGS, "--sub-format", "vtt",
        "-o", "source.%(ext)s", url,
    ]
    if extra:
        cmd[1:1] = extra
    run(cmd, cwd=vdir)


def download(url: str, vdir: Path) -> dict:
    vdir.mkdir(parents=True, exist_ok=True)
    source = vdir / "source.mp4"
    if not source.exists():
        log("[download] fetching media + subtitles …")
        try:
            _attempt(url, vdir)
        except RuntimeError as exc:
            text = str(exc)
            if "403" in text or "Sign in to confirm" in text:
                log("[download] retrying with alternate player clients")
                try:
                    _attempt(url, vdir, [
                        "--extractor-args", "youtube:player_client=web,android"])
                except RuntimeError as retry_exc:
                    raise _friendly(retry_exc)
            else:
                raise _friendly(exc)
    if not source.exists():
        raise SystemExit("download finished but source.mp4 is missing")

    info = read_json(vdir / "source.info.json", {}) or {}
    subtitle: Optional[Path] = None
    for lang in SUB_PREFERENCE:
        candidate = vdir / ("source.%s.vtt" % lang)
        if candidate.exists() and candidate.stat().st_size > 50:
            subtitle = candidate
            break
    return {
        "title": info.get("title") or "",
        "uploader": info.get("uploader") or "",
        "duration": float(info.get("duration") or 0),
        "subtitle": str(subtitle) if subtitle else None,
    }

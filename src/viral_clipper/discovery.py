"""Auto mode: pick recent long-form uploads from preferred channels (no API key)."""
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from .util import log, read_json, write_json

PRINT_FMT = "%(id)s\t%(duration)s\t%(title)s"
MIN_SECONDS = 8 * 60
MAX_SECONDS = 60 * 60


def load_channels(path: Path) -> List[str]:
    if not path.exists():
        raise SystemExit("channels file not found: %s" % path)
    channels = []
    for raw in path.read_text().splitlines():
        line = raw.split("#")[0].strip()
        if line:
            channels.append(line)
    if not channels:
        raise SystemExit("channels file is empty: %s" % path)
    return channels


def channel_url(channel: str) -> str:
    if channel.startswith("http"):
        return channel
    return "https://www.youtube.com/@%s/videos" % channel.lstrip("@")


def list_channel(channel: str, fetch: int = 12) -> List[Dict]:
    proc = subprocess.run(
        ["yt-dlp", "--flat-playlist", "--no-warnings",
         "--playlist-items", "1-%d" % fetch, "--print", PRINT_FMT,
         channel_url(channel)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0 and not proc.stdout.strip():
        log("[auto] %s unavailable: %s" % (channel, proc.stderr.strip().splitlines()[-1:]))
        return []
    entries = []
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or parts[0] in ("", "NA"):
            continue
        try:
            duration = float(parts[1])
        except ValueError:
            continue
        entries.append({"channel": channel.lstrip("@"), "id": parts[0],
                        "duration": duration, "title": parts[2]})
    return entries


def pick(channels: List[str], seen: Dict[str, str], limit: int = 1,
         min_seconds: float = MIN_SECONDS, max_seconds: float = MAX_SECONDS,
         fetch: int = 12, list_fn=None) -> List[Dict]:
    list_fn = list_fn or list_channel
    chosen: List[Dict] = []
    for channel in channels:
        for entry in list_fn(channel, fetch=fetch):
            if entry["id"] in seen:
                continue
            if not (min_seconds <= entry["duration"] <= max_seconds):
                continue
            entry["url"] = "https://youtu.be/" + entry["id"]
            chosen.append(entry)
            break
        if len(chosen) >= limit:
            break
    return chosen


def load_seen(path: Path) -> Dict[str, str]:
    return read_json(path, {}) or {}


def mark_seen(path: Path, video_id: str, title: str = "") -> None:
    seen = load_seen(path)
    seen[video_id] = {"title": title, "at": datetime.now(timezone.utc).isoformat()}
    write_json(path, seen)

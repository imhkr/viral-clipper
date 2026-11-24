"""Auto mode: pick recent uploads from preferred channels (no API key)."""
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from .util import log, read_json, write_json

PRINT_FMT = "%(id)s\t%(duration)s\t%(title)s\t%(view_count)s"

# profiles differ in what counts as a clip-worthy video length
PROFILE_RANGES = {
    "general": (8 * 60, 60 * 60),
    "kids": (60, 45 * 60),   # baby/game episodes run short
}


def load_channels(path: Path) -> List[Dict]:
    if not path.exists():
        raise SystemExit("channels file not found: %s" % path)
    channels = []
    for raw in path.read_text().splitlines():
        line = raw.split("#")[0].strip()
        if not line:
            continue
        parts = line.split()
        profile = parts[1].lower() if len(parts) > 1 else "general"
        if profile not in PROFILE_RANGES:
            raise SystemExit("unknown profile %r for channel %s" % (profile, parts[0]))
        channels.append({"handle": parts[0], "profile": profile})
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
        views = None
        if len(parts) > 3 and parts[3] not in ("", "NA"):
            try:
                views = int(float(parts[3]))
            except ValueError:
                views = None
        entries.append({"channel": channel.lstrip("@"), "id": parts[0],
                        "duration": duration, "title": parts[2], "views": views})
    return entries


def pick(channels: List[Dict], seen: Dict[str, str], limit: int = 1,
         fetch: int = 12, list_fn=None) -> List[Dict]:
    list_fn = list_fn or list_channel
    chosen: List[Dict] = []
    for spec in channels:
        handle = spec["handle"] if isinstance(spec, dict) else spec
        profile = spec.get("profile", "general") if isinstance(spec, dict) else "general"
        min_seconds, max_seconds = PROFILE_RANGES[profile]
        for entry in list_fn(handle, fetch=fetch):
            if entry["id"] in seen:
                continue
            if not (min_seconds <= entry["duration"] <= max_seconds):
                continue
            entry["profile"] = profile
            entry["url"] = "https://youtu.be/" + entry["id"]
            chosen.append(entry)
            break
        if len(chosen) >= limit:
            break
    return chosen


def _median(values) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def pick_category(spec: Dict, seen: Dict[str, str], fetch: int = 15,
                  list_fn=None):
    """Best unseen video for a category: highest views vs the channel median."""
    list_fn = list_fn or list_channel
    profile = spec["profile"]
    low, high = PROFILE_RANGES[profile]
    low = spec.get("min_seconds", low)
    high = spec.get("max_seconds", high)
    keywords = [k.lower() for k in spec.get("keywords", [])]
    candidates, channel_views = [], []
    for handle in spec["channels"]:
        entries = list_fn(handle, fetch=fetch)
        channel_views += [e["views"] for e in entries if e.get("views")]
        for entry in entries:
            entry["channel"] = handle.lstrip("@")
            if entry["id"] in seen:
                continue
            if not (low <= entry["duration"] <= high):
                continue
            if keywords and not any(k in entry["title"].lower() for k in keywords):
                continue
            candidates.append(entry)
    if not candidates:
        return None
    median = _median(channel_views)
    for entry in candidates:
        entry["breakout"] = round(entry["views"] / median, 2) if entry.get("views") and median else 0.0
    candidates.sort(key=lambda e: (e["breakout"], e.get("views") or 0), reverse=True)
    best = candidates[0]
    best["url"] = "https://youtu.be/" + best["id"]
    best["profile"] = profile
    return best


def load_seen(path: Path) -> Dict[str, str]:
    return read_json(path, {}) or {}


def mark_seen(path: Path, video_id: str, title: str = "") -> None:
    seen = load_seen(path)
    seen[video_id] = {"title": title, "at": datetime.now(timezone.utc).isoformat()}
    write_json(path, seen)

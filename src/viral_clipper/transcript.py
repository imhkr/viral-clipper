"""Transcript source: yt-dlp .vtt subtitles, cleaned for on-screen use."""
import html
import re
from pathlib import Path
from typing import List


TS = r"(\d{2}:\d{2}:\d{2}[.,]\d{3}|\d{2}:\d{2}[.,]\d{3})"
CUE_RE = re.compile(TS + r"\s*-->\s*" + TS + r"(.*)")
TAG_RE = re.compile(r"<[^>]+>")
# YouTube auto-captions mask profanity as [ __ ]; drawing that looks like a bug
CENSOR_RE = re.compile(r"\[\s*_+\s*\]")
NONSPEECH_RE = re.compile(r"\[(?:music|applause|laughter|silence|cheering)\]", re.I)


def _ts(value: str) -> float:
    value = value.replace(",", ".")
    parts = [float(p) for p in value.split(":")]
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + part
    return seconds


def _clean(text: str) -> str:
    text = TAG_RE.sub("", text)
    text = html.unescape(text).replace("\u200b", "")
    text = CENSOR_RE.sub(" ", text)
    text = NONSPEECH_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_vtt(raw: str) -> List[dict]:
    cues = []
    lines = raw.replace("\r\n", "\n").split("\n")
    index = 0
    while index < len(lines):
        match = CUE_RE.search(lines[index])
        if not match:
            index += 1
            continue
        start, end = _ts(match.group(1)), _ts(match.group(2))
        index += 1
        text_lines = []
        while index < len(lines) and lines[index].strip():
            text_lines.append(lines[index])
            index += 1
        text = _clean(" ".join(text_lines))
        if text:
            cues.append({"start": start, "end": end, "text": text})

    # Rolling auto-captions repeat accumulated text; keep only the growth.
    merged: List[dict] = []
    for cue in cues:
        if not merged:
            merged.append(cue)
            continue
        prev = merged[-1]
        if cue["text"] == prev["text"]:
            prev["end"] = max(prev["end"], cue["end"])
        elif cue["text"].startswith(prev["text"]):
            prev["text"] = cue["text"]
            prev["end"] = max(prev["end"], cue["end"])
        elif prev["text"].startswith(cue["text"]):
            prev["end"] = max(prev["end"], cue["end"])
        else:
            merged.append(cue)
    return merged


SENTENCE_END = re.compile(r"[.?!।]$")


def normalize(cues: List[dict], max_chars: int = 100, max_gap: float = 0.6) -> List[dict]:
    segments: List[dict] = []
    for cue in cues:
        if segments:
            prev = segments[-1]
            gap = cue["start"] - prev["end"]
            joined = len(prev["text"]) + len(cue["text"])
            if (-0.2 <= gap <= max_gap and joined <= max_chars
                    and not SENTENCE_END.search(prev["text"])):
                prev["text"] = (prev["text"] + " " + cue["text"]).strip()
                prev["end"] = cue["end"]
                continue
        segments.append(dict(cue))
    return segments


def from_vtt(path: Path) -> List[dict]:
    return normalize(parse_vtt(path.read_text(encoding="utf-8", errors="replace")))

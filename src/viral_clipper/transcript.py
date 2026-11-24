"""Transcript sources: yt-dlp .vtt subtitles (preferred) → Gemini audio fallback."""
import base64
import html
import json
import re
from pathlib import Path
from typing import List, Optional

from .util import log, run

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


AUDIO_PROMPT = (
    "Transcribe this audio. It may be Hindi, English, or Hinglish (mixed). "
    "Return strict JSON: {\"segments\":[{\"start\":<seconds from audio start>,"
    "\"end\":<seconds>,\"text\":\"<verbatim>\"}]}. "
    "Segment at natural sentence boundaries, 2-15 seconds each. No other keys."
)


def from_audio(client, model: str, source: Path, vdir: Path, ledger=None) -> List[dict]:
    """Fallback: send audio chunks to a multimodal model. Timestamps are estimates."""
    audio = vdir / "audio.mp3"
    if not audio.exists():
        log("[transcript] no subtitles — extracting audio for model transcription")
        run(["ffmpeg", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000",
             "-b:a", "32k", str(audio)])
    total = 0.0
    out: List[dict] = []
    chunk_index = 0
    while True:
        chunk = vdir / ("audio-chunk-%02d.mp3" % chunk_index)
        run(
            ["ffmpeg", "-y", "-ss", str(chunk_index * 600), "-t", "600",
             "-i", str(audio), "-c", "copy", str(chunk)], check=False
        )
        if not chunk.exists() or chunk.stat().st_size < 2000:
            break
        payload = base64.b64encode(chunk.read_bytes()).decode()
        resp = client.chat.completions.create(
            model=model,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": AUDIO_PROMPT},
                    {"type": "input_audio",
                     "input_audio": {"data": payload, "format": "mp3"}},
                ],
            }],
            temperature=0,
        )
        if ledger is not None:
            ledger.add("transcript", model, resp.usage)
        data = json.loads(resp.choices[0].message.content)
        for seg in data.get("segments", []):
            out.append({
                "start": float(seg["start"]) + chunk_index * 600,
                "end": float(seg["end"]) + chunk_index * 600,
                "text": str(seg["text"]).strip(),
                "estimated": True,
            })
        total += 600
        chunk_index += 1
        if chunk_index > 30:  # 5h hard cap; CLI already refuses >3h
            break
    if not out:
        raise SystemExit(
            "no subtitles and audio transcription returned nothing — "
            "rerun with --no-captions or supply a video with captions"
        )
    return out

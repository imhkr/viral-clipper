"""Transcript segments → transparent caption PNGs (no libass needed).

This ffmpeg build has no `subtitles`/`drawtext` filters, so captions are rendered
with Pillow and overlaid per cue. Renders identically on any ffmpeg build.
"""
import re
import subprocess
from pathlib import Path
from typing import List, Optional

from PIL import Image, ImageDraw, ImageFont

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
CANVAS = (1080, 1920)
FONT_SIZE = 62
LINE_HEIGHT = 78
MAX_LINE_CHARS = 24
MAX_TEXT_WIDTH = 920
BOTTOM_MARGIN = 300
MAX_CUE_SECONDS = 4.0

LATIN_FAMILIES = ("Helvetica Neue", "Helvetica", "Arial")
DEVANAGARI_FAMILIES = ("Noto Sans Devanagari", "Devanagari MT",
                       "Kohinoor Devanagari", "Shree Devanagari 714")

_font_cache = {}
_shaping_warned = False


def _warn_shaping_once() -> None:
    """Without libraqm, Devanagari conjuncts/matras render imperfectly."""
    global _shaping_warned
    if _shaping_warned:
        return
    from PIL import features
    if not features.check("raqm"):
        from .util import log
        log("[captions] warning: Pillow has no libraqm — Devanagari shaping may be imperfect")
        _shaping_warned = True


def _fc_file(families) -> Optional[str]:
    """Resolve a family to a font file, rejecting fontconfig's silent substitutes."""
    for family in families:
        try:
            result = subprocess.run(
                ["fc-match", "-f", "%{family}|%{file}", family],
                capture_output=True, text=True, timeout=5)
        except (FileNotFoundError, subprocess.SubprocessError):
            continue
        matched, _, path = result.stdout.partition("|")
        first_family = matched.split(",")[0].strip().lower()
        if path and Path(path).exists() and first_family == family.lower():
            return path
    return None


def font_path(devanagari: bool) -> str:
    key = "dev" if devanagari else "latin"
    if key not in _font_cache:
        found = _fc_file(DEVANAGARI_FAMILIES if devanagari else LATIN_FAMILIES)
        if not found:
            raise SystemExit(
                "no usable caption font found (tried %s) — install one with fc-list"
                % (", ".join(DEVANAGARI_FAMILIES if devanagari else LATIN_FAMILIES)))
        _font_cache[key] = found
    return _font_cache[key]


def chunk(text: str, start: float, end: float) -> List[dict]:
    words = text.split()
    if not words:
        return []
    total_chars = sum(len(w) for w in words) + max(0, len(words) - 1)
    duration = max(0.5, end - start)
    cues, current, size = [], [], 0
    for word in words:
        grows = size + len(word) + (1 if current else 0)
        projected = duration * grows / max(total_chars, 1)
        if current and (grows > MAX_LINE_CHARS or projected > MAX_CUE_SECONDS):
            cues.append(current)
            current, size = [], 0
        current.append(word)
        size = size + len(word) + (1 if size else 0)
    if current:
        cues.append(current)

    out, elapsed = [], 0.0
    for index, cue in enumerate(cues):
        value = " ".join(cue)
        share = duration * len(value) / max(total_chars, 1)
        end_at = start + duration if index == len(cues) - 1 else start + elapsed + share
        out.append({"start": start + elapsed, "end": end_at, "text": value})
        elapsed = end_at - start
    return out


def wrap(text: str, font, draw) -> List[str]:
    words, lines, current = text.split(), [], ""
    for word in words:
        trial = (current + " " + word).strip()
        if current and draw.textlength(trial, font=font) > MAX_TEXT_WIDTH:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines[:3]


def render_png(text: str, dest: Path) -> Path:
    image = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    devanagari = bool(DEVANAGARI.search(text))
    if devanagari:
        _warn_shaping_once()
    font = ImageFont.truetype(font_path(devanagari), FONT_SIZE)
    lines = wrap(text, font, draw)
    top = CANVAS[1] - BOTTOM_MARGIN - LINE_HEIGHT * len(lines)
    for index, line in enumerate(lines):
        width = draw.textlength(line, font=font)
        draw.text(
            ((CANVAS[0] - width) / 2, top + index * LINE_HEIGHT),
            line, font=font, fill=(255, 255, 255, 255),
            stroke_width=6, stroke_fill=(0, 0, 0, 255),
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    image.save(dest)
    return dest


def render_cues(segments: List[dict], start: float, end: float,
                dest_dir: Path, tag: str) -> List[dict]:
    cues: List[dict] = []
    for segment in segments:
        if segment["end"] <= start or segment["start"] >= end:
            continue
        seg_start = max(segment["start"], start) - start
        seg_end = min(segment["end"], end) - start
        for cue in chunk(segment["text"], seg_start, seg_end):
            path = dest_dir / ("%s-%03d.png" % (tag, len(cues)))
            render_png(cue["text"].replace("{", "(").replace("}", ")"), path)
            cues.append({"path": path, "start": round(cue["start"], 2),
                         "end": round(cue["end"], 2)})
    return cues

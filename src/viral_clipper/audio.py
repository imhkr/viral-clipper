"""Cheap local signals: per-second loudness (PCM RMS) and silence spans."""
import math
import re
import subprocess
from array import array
from pathlib import Path
from typing import List, Tuple

from .util import run

SAMPLE_RATE = 8000
SILENCE_START_RE = re.compile(r"silence_start:\s*([\d.]+)")
SILENCE_END_RE = re.compile(r"silence_end:\s*([\d.]+)")


def per_second_loudness(source: Path, duration: float) -> List[float]:
    """RMS dBFS for each second, decoded straight from ffmpeg stdout.

    Log-parsing ebur128 output is fragile across ffmpeg builds; raw PCM is not.
    """
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(source),
         "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise SystemExit("could not decode audio from %s" % source)
    samples = array("h")
    samples.frombytes(proc.stdout[: len(proc.stdout) // 2 * 2])

    window = SAMPLE_RATE
    series: List[float] = []
    for start in range(0, len(samples), window):
        chunk = samples[start:start + window]
        if not chunk:
            break
        energy = sum(float(value) * value for value in chunk) / len(chunk)
        rms = math.sqrt(energy) if energy > 0 else 1.0
        series.append(round(20 * math.log10(rms / 32768.0), 2))
    target = max(1, int(duration) + 1)
    return series[:target] + [min(series or [-60.0])] * max(0, target - len(series))


def silences(source: Path) -> List[Tuple[float, float]]:
    out = run([
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(source),
        "-af", "silencedetect=noise=-35dB:d=0.8", "-f", "null", "-",
    ])
    spans, start = [], None
    for line in out.splitlines():
        match = SILENCE_START_RE.search(line)
        if match:
            start = float(match.group(1))
        match = SILENCE_END_RE.search(line)
        if match and start is not None:
            spans.append((start, float(match.group(1))))
            start = None
    return spans

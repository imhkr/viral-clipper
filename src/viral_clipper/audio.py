"""Cheap local signals: per-second loudness (PCM RMS) and silence spans."""
import math
import subprocess
from array import array
from pathlib import Path
from typing import List, Tuple

SAMPLE_RATE = 8000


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


def silences(series: List[float], threshold: float = -35.0,
             min_len: float = 0.8) -> List[Tuple[float, float]]:
    """Silence spans derived from the loudness series — no second decode pass."""
    spans: List[Tuple[float, float]] = []
    start = None
    for second, level in enumerate(series):
        quiet = level < threshold
        if quiet and start is None:
            start = float(second)
        elif not quiet and start is not None:
            if second - start >= min_len:
                spans.append((start, float(second)))
            start = None
    if start is not None and len(series) - start >= min_len:
        spans.append((start, float(len(series))))
    return spans

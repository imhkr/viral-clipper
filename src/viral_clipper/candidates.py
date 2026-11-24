"""Deterministic candidate windows: loudness peaks expanded to sentence boundaries."""
from statistics import median
from typing import Dict, List

MIN_LEN = 20.0
MAX_LEN = 60.0
MAX_CANDIDATES = 15
VERSION = 5          # bump when window logic changes (invalidates cached candidates)
PEAK_WINDOW = 20.0   # non-max suppression radius
HOOK_LEAD = 22.0     # how far before a peak a window may start
DEDUPE_IOU = 0.8     # only near-identical windows collapse
DEDUPE_CENTER = 20.0  # windows centred this close are the same moment
NO_TRANSCRIPT_LEN = 30.0  # no sentence boundaries to snap to: use a longer span
MIN_PEAKS = 8        # steady audio (gameplay, music) yields few peaks; fill a grid


def _zscore(series: List[float]) -> List[float]:
    if not series:
        return []
    center = median(series)
    deviations = [abs(v - center) for v in series]
    mad = median(deviations) * 1.4826
    return [(v - center) / max(mad, 1.0) for v in series]


def _peaks(z: List[float], threshold: float = 1.0) -> List[float]:
    found: List[float] = []
    for second in range(1, len(z) - 1):
        if z[second] < threshold or z[second] < z[second - 1] or z[second] < z[second + 1]:
            continue
        if found and second - found[-1] < PEAK_WINDOW:
            continue
        found.append(float(second))
    return found


def _window_for(peak: float, segments: List[dict], total: float):
    if not segments:
        start = max(0.0, peak - NO_TRANSCRIPT_LEN / 2)
        return start, min(total, start + NO_TRANSCRIPT_LEN)
    anchor = 0
    for index, seg in enumerate(segments):
        if seg["start"] <= peak:
            anchor = index
        else:
            break
    start_index = anchor
    while start_index > 0 and segments[anchor]["start"] - segments[start_index]["start"] < HOOK_LEAD:
        start_index -= 1
    start = segments[start_index]["start"]
    end = start
    index = start_index
    while index < len(segments):
        end = segments[index]["end"]
        if end - start >= MIN_LEN and end >= peak + 4:
            break
        index += 1
    end = min(end, start + MAX_LEN, total)
    if end - start < MIN_LEN:
        end = min(total, start + MIN_LEN)
    return start, end


def _fill_peaks(z: List[float], peaks: List[float], duration: float) -> List[float]:
    """Steady audio has no dynamic range: top up with a grid snapped to local maxima."""
    if len(peaks) >= MIN_PEAKS or len(z) < 10:
        return peaks
    filled = list(peaks)
    step = duration / (MIN_PEAKS + 1)
    for index in range(1, MIN_PEAKS + 1):
        target = index * step
        low, high = int(max(1, target - 5)), int(min(len(z) - 1, target + 5))
        if low >= high:
            continue
        best = max(range(low, high), key=lambda second: z[second])
        if all(abs(best - existing) >= PEAK_WINDOW for existing in filled):
            filled.append(float(best))
    return filled


def _same_moment(a, b) -> bool:
    center_a = (a[0] + a[1]) / 2
    center_b = (b[0] + b[1]) / 2
    return abs(center_a - center_b) < DEDUPE_CENTER or _iou(a, b) > DEDUPE_IOU


def _iou(a, b) -> float:
    overlap = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    return overlap / union if union > 0 else 0.0


def build(segments: List[dict], loudness: List[float], duration: float) -> List[Dict]:
    z = _zscore(loudness)
    peaks = _fill_peaks(z, _peaks(z), duration) or [duration / 3, duration * 2 / 3]

    windows = []
    for peak in peaks:
        start, end = _window_for(peak, segments, duration)
        if end - start < MIN_LEN:
            continue
        windows.append({"start": round(start, 2), "end": round(end, 2), "peak": peak})

    windows.sort(key=lambda w: -z[int(w["peak"])] if int(w["peak"]) < len(z) else 0)
    kept: List[Dict] = []
    for window in windows:
        span = (window["start"], window["end"])
        if any(_same_moment(span, (k["start"], k["end"])) for k in kept):
            # sentence snapping collapsed it onto a neighbour; try a tight window
            centered = (max(0.0, window["peak"] - 12.0),
                        min(duration, window["peak"] + 12.0))
            if (centered[1] - centered[0] < MIN_LEN
                    or any(_same_moment(centered, (k["start"], k["end"]))
                           for k in kept)):
                continue
            window["start"], window["end"] = round(centered[0], 2), round(centered[1], 2)
        kept.append(window)
        if len(kept) >= MAX_CANDIDATES:
            break

    kept.sort(key=lambda w: w["start"])
    for index, window in enumerate(kept, start=1):
        window["id"] = "c%02d" % index
        window["energy_z"] = round(z[int(window["peak"])] if int(window["peak"]) < len(z) else 0.0, 2)
        window["text"] = " ".join(
            s["text"] for s in segments
            if s["start"] < window["end"] and s["end"] > window["start"]
        ).strip()
    return kept

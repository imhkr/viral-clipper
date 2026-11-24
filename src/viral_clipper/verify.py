"""Vision confirmation: sample frames per finalist, keep or drop, nudge the start."""
import base64
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List

from .util import log, retry

FRAME_COUNT = 6

PROMPT = """These are {count} frames sampled evenly across a candidate clip.

Claim/title: {title}
Transcript: {text}

Return strict JSON only:
{{"keep":true,"visual_supports":true,"crop_safe":true,"start_adjust_s":0,
"subjects":"names of people/characters on screen, comma separated, empty if none",
"note":"<=15 words"}}

- keep: should this become a short clip?
- visual_supports: do the frames match what the transcript claims (not two people off-camera)?
- crop_safe: would a centered 9:16 vertical crop keep the subject visible?
- start_adjust_s: -2..2, shift the start if the hook lands late or early. Use 0 if unsure.
- subjects: name identifiable people or game/show characters (e.g. "Franklin", "Simeon"); empty string if none."""


def extract_frames(source: Path, start: float, end: float, outdir: Path, tag: str) -> List[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    span = max(1.0, end - start)
    frames = []
    for index in range(FRAME_COUNT):
        moment = start + span * (index + 0.5) / FRAME_COUNT
        path = outdir / ("%s-f%d.jpg" % (tag, index))
        if not path.exists():
            from .util import run
            run(["ffmpeg", "-y", "-ss", "%.2f" % moment, "-i", str(source),
                 "-frames:v", "1", "-vf", "scale=512:-2", "-q:v", "6", str(path)])
        frames.append(path)
    return frames


def _payload(frames: List[Path], item: dict) -> list:
    content = [{"type": "text", "text": PROMPT.format(
        count=len(frames), title=item.get("title", ""), text=item["text"])}]
    for frame in frames:
        encoded = base64.b64encode(frame.read_bytes()).decode()
        content.append({"type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + encoded}})
    return content


def _ask_vision(client, cfg, payload, ledger):
    def call():
        # no max_tokens: reasoning models spend the budget on hidden reasoning and
        # return empty content with finish_reason=length
        response = client.chat.completions.create(
            model=cfg.vision_model,
            messages=[{"role": "user", "content": payload}],
            temperature=0.1,
        )
        content = (response.choices[0].message.content or "").strip()
        if not content:
            raise RuntimeError("empty vision response")
        ledger.add("verify", cfg.vision_model, response.usage)
        return content
    return retry(call)


def _verify_one(client, cfg, item: dict, source: Path, frame_dir: Path, ledger) -> dict:
    try:
        frames = extract_frames(source, item["start"], item["end"], frame_dir, item["id"])
        content = _ask_vision(client, cfg, _payload(frames, item), ledger)
        data = json.loads(content)
        item["keep"] = bool(data.get("keep", True))
        item["visual_supports"] = bool(data.get("visual_supports", True))
        item["crop_safe"] = bool(data.get("crop_safe", True))
        item["start_adjust_s"] = max(-2.0, min(2.0, float(data.get("start_adjust_s", 0) or 0)))
        item["visual_subjects"] = str(data.get("subjects", ""))[:120]
        item["visual_note"] = str(data.get("note", ""))[:160]
    except Exception as exc:  # noqa: BLE001 — vision is confirmation, never a blocker
        log("[verify] %s skipped (vision error: %s) — keeping by score" % (item["id"], exc))
        item.setdefault("keep", True)
        item.setdefault("visual_note", "vision unavailable: %s" % str(exc)[:80])
    return item


def verify(client, cfg, items: List[dict], source: Path, vdir: Path, ledger) -> List[dict]:
    frame_dir = vdir / "frames"
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_verify_one, client, cfg, item, source, frame_dir, ledger)
                   for item in items]
        return [f.result() for f in futures]


MIN_TOTAL = 3.0  # below this the clip is not worth shipping; fewer clips is better


def final(verified: List[dict], limit: int = 5, total_duration: float = 0.0) -> List[dict]:
    eligible = [i for i in verified
                if i.get("keep", True) and (i.get("total") or 0) >= MIN_TOTAL]
    chosen = eligible[:limit]
    if not chosen:
        log("[select] no clip reached %.1f — returning none instead of shipping weak clips"
            % MIN_TOTAL)
    for item in chosen:
        item["final_start"] = max(0.0, item["start"] + item.get("start_adjust_s", 0))
        item["final_end"] = item["end"]
        if total_duration:
            item["final_end"] = min(item["final_end"], total_duration)
        if item["final_end"] - item["final_start"] < 20:
            item["final_start"] = max(0.0, item["final_end"] - 20)
    return chosen

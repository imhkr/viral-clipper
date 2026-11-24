"""Vision confirmation: sample frames per finalist, keep or drop, nudge the start."""
import base64
import json
from pathlib import Path
from typing import List

from .util import log, retry

FRAME_COUNT = 6

PROMPT = """These are {count} frames sampled evenly across a candidate clip.

Claim/title: {title}
Transcript: {text}

Return strict JSON only:
{{"keep":true,"visual_supports":true,"crop_safe":true,"start_adjust_s":0,"note":"<=15 words"}}

- keep: should this become a short clip?
- visual_supports: do the frames match what the transcript claims (not two people off-camera)?
- crop_safe: would a centered 9:16 vertical crop keep the subject visible?
- start_adjust_s: -2..2, shift the start if the hook lands late or early. Use 0 if unsure."""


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


def verify(client, cfg, items: List[dict], source: Path, vdir: Path, ledger) -> List[dict]:
    frame_dir = vdir / "frames"
    for item in items:
        try:
            frames = extract_frames(source, item["start"], item["end"], frame_dir, item["id"])
            response = retry(lambda: client.chat.completions.create(
                model=cfg.vision_model,
                messages=[{"role": "user", "content": _payload(frames, item)}],
                temperature=0.1,
            ))
            ledger.add("verify", cfg.vision_model, response.usage)
            data = json.loads(response.choices[0].message.content)
            item["keep"] = bool(data.get("keep", True))
            item["visual_supports"] = bool(data.get("visual_supports", True))
            item["crop_safe"] = bool(data.get("crop_safe", True))
            item["start_adjust_s"] = max(-2.0, min(2.0, float(data.get("start_adjust_s", 0) or 0)))
            item["visual_note"] = str(data.get("note", ""))[:160]
        except Exception as exc:  # noqa: BLE001 — vision is confirmation, never a blocker
            log("[verify] %s skipped (vision error: %s) — keeping by score" % (item["id"], exc))
            item.setdefault("keep", True)
            item.setdefault("visual_note", "vision unavailable: %s" % str(exc)[:80])
    return items


def final(verified: List[dict], limit: int = 5, total_duration: float = 0.0) -> List[dict]:
    kept = [i for i in verified if i.get("keep", True)]
    dropped = [i for i in verified if not i.get("keep", True)]
    chosen = (kept + dropped)[:limit]
    for item in chosen:
        item["final_start"] = max(0.0, item["start"] + item.get("start_adjust_s", 0))
        item["final_end"] = item["end"]
        if total_duration:
            item["final_end"] = min(item["final_end"], total_duration)
        if item["final_end"] - item["final_start"] < 20:
            item["final_start"] = max(0.0, item["final_end"] - 20)
    return chosen

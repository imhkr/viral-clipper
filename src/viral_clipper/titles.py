"""Final display titles: creator + character/context, generated after vision."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import List

from .util import log, retry

MAX_LEN = 70

PROMPT = """Write the title for a short clip cut from this video.

Creator/channel: {creator}
Source video title: {video_title}
Clip transcript: {text}
What the clip looks like: {visual}

Rules:
- include the creator name and the name of the person, character, or subject in the clip
- if Subjects lists names, use one of them; if a game/show character is visible or named, use their name
- if no subject is named anywhere, use the game/show/podcast name instead
- max 70 characters, no emojis, no hashtags, no quotes, no "viral" clickbait
- plain text only

Return strict JSON: {{"title":"..."}}"""


def _parse(raw: str) -> str:
    text = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    data = json.loads(text)
    title = str(data.get("title", "")).strip().strip('"')
    return title[:MAX_LEN]


def _one(client, cfg, item: dict, creator: str, video_title: str, ledger) -> dict:
    messages = [{"role": "user", "content": PROMPT.format(
        creator=creator or "unknown",
        video_title=video_title or "unknown",
        text=item.get("text", "")[:1200],
        visual="%s — %s" % (item.get("visual_subjects") or "no named subjects",
                            item.get("visual_note") or "no description"),
    )}]
    for model in (cfg.score_model, cfg.fallback_model):
        try:
            response = retry(lambda: client.chat.completions.create(
                model=model, messages=messages, temperature=0.3,
            ))
            ledger.add("titles", model, response.usage)
            title = _parse(response.choices[0].message.content or "")
            if title:
                item["rubric_title"] = item.get("title")
                item["title"] = title
                return item
        except Exception as exc:  # noqa: BLE001 — keep the rubric title
            log("[titles] %s failed for %s: %s" % (model, item.get("id"), exc))
    return item


def generate(client, cfg, items: List[dict], creator: str, video_title: str,
             ledger) -> List[dict]:
    if not items:
        return items
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_one, client, cfg, item, creator, video_title, ledger)
                   for item in items]
        return [f.result() for f in futures]

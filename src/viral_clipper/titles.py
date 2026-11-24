"""Final display titles: creator + character/context, generated after vision."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import List

from .util import log, retry

MAX_LEN = 70

PROMPT = """Write upload metadata for a short clip cut from this video.

Creator/channel: {creator}
Source video title: {video_title}
Source URL: {source_url}
Clip transcript: {text}
What the clip looks like: {visual}

Rules:
- title: include the creator name and the name of the person, character, or subject in the clip.
  If Subjects lists names, use one of them. Max 70 chars, no emojis, no hashtags, no quotes.
- description: 1-2 plain sentences, mention the creator and what happens; max 280 chars.
- hashtags: 5-8 lowercase tags without '#', relevant to the clip and audience.

Return strict JSON:
{{"title":"...","description":"...","hashtags":["tag1","tag2"]}}"""


def _clean_tags(values) -> list:
    tags = []
    for value in values or []:
        tag = re.sub(r"[^0-9a-zA-Z\u0900-\u097F]", "", str(value).lstrip("#").lower())
        if 2 <= len(tag) <= 20 and tag not in tags:
            tags.append(tag)
    return tags[:8]


def _parse(raw: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    data = json.loads(text)
    return {
        "title": str(data.get("title", "")).strip().strip('"')[:MAX_LEN],
        "description": str(data.get("description", "")).strip()[:300],
        "hashtags": _clean_tags(data.get("hashtags")),
    }


def _one(client, cfg, item: dict, creator: str, video_title: str, ledger,
         source_url: str = "") -> dict:
    messages = [{"role": "user", "content": PROMPT.format(
        creator=creator or "unknown",
        video_title=video_title or "unknown",
        source_url=source_url or "unknown",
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
            meta = _parse(response.choices[0].message.content or "")
            if meta["title"]:
                item["rubric_title"] = item.get("title")
                item["title"] = meta["title"]
                item["description"] = meta["description"]
                item["hashtags"] = meta["hashtags"]
                return item
        except Exception as exc:  # noqa: BLE001 — keep the rubric title
            log("[titles] %s failed for %s: %s" % (model, item.get("id"), exc))
    return item


def generate(client, cfg, items: List[dict], creator: str, video_title: str,
             ledger, source_url: str = "") -> List[dict]:
    if not items:
        return items
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_one, client, cfg, item, creator, video_title,
                               ledger, source_url) for item in items]
        return [f.result() for f in futures]

"""LLM rubric pass: score each candidate window independently, keep the top 8."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List

from .util import log, retry

WEIGHTS = {"hook": 1.5, "standalone": 1.0, "emotion": 1.2, "payoff": 1.0,
           "quotable": 0.8, "pacing": 0.5}
CRITERIA = tuple(WEIGHTS)

SYSTEM = {
    "general": (
        "You score candidate clips cut from a long video. Be skeptical: most moments do not "
        "deserve to be a clip. Score each criterion 0-10 (10 = outstanding). "
        "Return strict JSON only."
    ),
    "kids": (
        "You score candidate clips from a children's video for toddlers (2-5 years old). "
        "Judge what actually holds a toddler: bright motion, surprise, music, repetition, "
        "simple cause and effect. Talking heads score low; action scores high. "
        "Return strict JSON only."
    ),
}

CRITERIA_TEXT = {
    "general": (
        "- hook: does the opening ~3 seconds create tension, a question, or an irresistible claim?\n"
        "- standalone: understandable with no prior context?\n"
        "- emotion: real spike — laughter, anger, surprise, awe, revelation?\n"
        "- payoff: does it resolve, or deliberately cliffhang?\n"
        "- quotable: is there one line someone would screenshot or repeat?\n"
        "- pacing: 10 = tight throughout, 0 = dead air inside the window."
    ),
    "kids": (
        "- hook: do the first ~3 seconds grab a toddler — bright motion, sound, surprise?\n"
        "- standalone: does the moment make sense on its own for a small child?\n"
        "- emotion: delight, giggles, curiosity, or wonder?\n"
        "- payoff: is there a satisfying visual or musical beat at the end?\n"
        "- quotable: a catchy line, song hook, or action a child would repeat?\n"
        "- pacing: 10 = constant motion or music, 0 = static talking/empty frames."
    ),
}

PROMPT = """Video: {title}

Candidate window ({start}-{end}s):
Transcript: {text}

Criteria:
{criteria}

Return JSON exactly like:
{{"id":"{id}","hook":0,"standalone":0,"emotion":0,"payoff":0,"quotable":0,"pacing":0,
"hook_line":"verbatim opening line","title":"short catchy title in the transcript's language",
"reason":"one sentence, <=20 words"}}"""


def weighted_total(scores: Dict[str, float]) -> float:
    total = sum(WEIGHTS[k] * float(scores.get(k, 0)) for k in CRITERIA)
    return round(total / sum(WEIGHTS.values()), 2)


def _parse(raw: str) -> dict:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    data = json.loads(text)
    if isinstance(data, list):
        data = data[0]
    if "clips" in data:
        data = data["clips"][0]
    return data


def _create(client, model: str, messages, temperature: float = 0.2):
    def call(**kwargs):
        return client.chat.completions.create(
            model=model, messages=messages, temperature=temperature, **kwargs)

    try:
        response = call(max_tokens=400, response_format={"type": "json_object"})
    except Exception as exc:  # gateway may not support response_format / max_tokens
        if "response_format" in str(exc) or "json_object" in str(exc):
            response = call(max_tokens=400)
        else:
            raise
    content = (response.choices[0].message.content or "").strip()
    if not content and response.choices[0].finish_reason == "length":
        # reasoning model consumed the budget; retry uncapped
        response = call()
    return response


def _score_one(client, cfg, window: dict, video_title: str, ledger,
               profile: str = "general") -> dict:
    transcript_text = window["text"] or "(no speech in this window — judge from timing only)"
    messages = [
        {"role": "system", "content": SYSTEM[profile]},
        {"role": "user", "content": PROMPT.format(
            title=video_title, start=window["start"], end=window["end"],
            text=transcript_text, id=window["id"], criteria=CRITERIA_TEXT[profile])},
    ]
    last_error = None
    for model in (cfg.score_model, cfg.fallback_model):
        try:
            response = retry(lambda: _create(client, model, messages))
            ledger.add("score", model, response.usage)
            raw = response.choices[0].message.content
            try:
                data = _parse(raw)
            except Exception:
                log("[score] unparseable response for %s: %s" % (window["id"], raw[:300]))
                raise
            result = {k: float(max(0, min(10, data.get(k, 0)))) for k in CRITERIA}
            result.update({
                "id": window["id"], "start": window["start"], "end": window["end"],
                "text": window["text"], "energy_z": window.get("energy_z"),
                "hook_line": str(data.get("hook_line", ""))[:160],
                "title": str(data.get("title", ""))[:120],
                "reason": str(data.get("reason", ""))[:240],
                "model": model,
            })
            result["total"] = weighted_total(result)
            return result
        except Exception as exc:  # noqa: BLE001 — try the fallback model next
            last_error = exc
            log("[score] %s failed for %s: %s" % (model, window["id"], exc))
    raise RuntimeError("scoring failed for %s: %s" % (window["id"], last_error))


def score_windows(client, cfg, windows: List[dict], video_title: str, ledger,
                  profile: str = "general") -> List[dict]:
    if not windows:
        return []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(_score_one, client, cfg, w, video_title, ledger, profile)
                   for w in windows]
        results = [f.result() for f in futures]
    return sorted(results, key=lambda r: -r["total"])


def select(scored: List[dict], limit: int = 8, min_gap: float = 90.0) -> List[dict]:
    chosen: List[dict] = []
    for item in scored:
        if any(abs(item["start"] - other["start"]) < min_gap for other in chosen):
            continue
        chosen.append(item)
        if len(chosen) >= limit:
            break
    return chosen
